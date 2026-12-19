//! Reject large module declarations before Wasmi begins validation or translation.
use crate::api::GuestSettings;
use crate::{Error, Result, Runtime, isolation};
use wasmparser::{
    BinaryReader, ElementItems, Encoding, Parser, Payload, TableInit, TypeRef, ValType,
};

const MAX_TYPES: u32 = 4096;
const MAX_FUNCTIONS: u32 = 4096;
pub(crate) const MAX_IMPORTS: u32 = 32;
const MAX_EXPORTS: u32 = 128;
const MAX_EXPORT_NAME: usize = 255;
const MAX_GLOBALS: u32 = 256;
const MAX_SEGMENTS: u32 = 128;
pub(crate) const MAX_TABLE_ENTRIES: u64 = 4096;
const MAX_CODE_BYTES: u32 = 1024 * 1024;
const MAX_DATA_BYTES: usize = 1024 * 1024;
const MAX_BODY_BYTES: usize = 64 * 1024;
const MAX_LOCALS: u32 = 4096;
const TOTAL_LOCALS: u32 = 65_536;
const MAX_FUNC_PARAMS_RESULTS: u32 = 32;
const PAGE: u64 = 64 * 1024;

fn invalid(reason: &'static str) -> Error {
    Error::new("E_MODULE", reason)
}

fn bad_import(reason: &'static str) -> Error {
    Error::new("E_IMPORT", reason)
}

fn malformed(_: wasmparser::BinaryReaderError) -> Error {
    invalid("malformed WebAssembly encoding")
}

fn cap(value: u32, limit: u32, reason: &'static str) -> Result<()> {
    if value > limit {
        Err(invalid(reason))
    } else {
        Ok(())
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum GuestProfile {
    Wasm,
    Python,
    #[cfg(feature = "connected-io")]
    Connected,
}

impl From<Runtime> for GuestProfile {
    fn from(runtime: Runtime) -> Self {
        match runtime {
            Runtime::Wasm => Self::Wasm,
            Runtime::Python => Self::Python,
        }
    }
}

pub(crate) fn capability_arity(module: &str, name: &str, profile: GuestProfile) -> Option<u8> {
    match (module, name) {
        ("toyboxes", "log") => Some(2),
        ("toyboxes", "source") if profile == GuestProfile::Python => Some(2),
        #[cfg(feature = "connected-io")]
        ("toyboxes", "net_send" | "net_recv") if profile == GuestProfile::Connected => Some(2),
        ("toyboxes", "env" | "read" | "write") => Some(4),
        _ => None,
    }
}

/// Shape checks only. The execution engine still fully validates the module
/// and verifies entry point and host signatures before supplying capabilities.
pub(crate) fn check(wasm: &[u8], spec: GuestSettings<'_>, profile: GuestProfile) -> Result<()> {
    if wasm.len() > isolation::MODULE_CAP {
        return Err(Error::new("E_SIZE", "guest module exceeds its size limit"));
    }
    // One byte per type. Non-matching signatures use zero; only 2/4 matter.
    let mut arities = [0_u8; MAX_TYPES as usize];
    let mut type_count = 0;
    let mut seen = 0_u16;
    let mut remaining_locals = TOTAL_LOCALS;
    let pages = (isolation::linear_memory_cap_for(spec) as u64) / PAGE;
    for payload in Parser::new(0).parse_all(wasm) {
        let payload = payload.map_err(malformed)?;
        if let Some((id @ 1..=13, _)) = payload.as_section() {
            let mask = 1_u16 << id;
            if seen & mask != 0 {
                return Err(invalid("duplicate WebAssembly section"));
            }
            seen |= mask;
        }
        match payload {
            Payload::Version {
                num: 1,
                encoding: Encoding::Module,
                ..
            } => {}
            Payload::Version { .. } => return Err(invalid("expected a core WebAssembly 1 module")),
            Payload::TypeSection(section) => {
                type_count = section.count();
                cap(type_count, MAX_TYPES, "too many function types")?;
                // Read the supported plain function type encoding directly
                // using wasmparser's checked readers. Do not materialize GC
                // recursive groups merely to reject them afterwards.
                let offset = section.original_position();
                let bytes = wasm
                    .get(offset..section.range().end)
                    .ok_or_else(|| invalid("invalid type section range"))?;
                let mut reader = BinaryReader::new(bytes, offset);
                for arity in &mut arities[..type_count as usize] {
                    if reader.read_u8().map_err(malformed)? != 0x60 {
                        return Err(invalid("only plain function types are supported"));
                    }
                    let params = reader.read_var_u32().map_err(malformed)?;
                    cap(
                        params,
                        MAX_FUNC_PARAMS_RESULTS,
                        "too many function parameters",
                    )?;
                    let mut all_i32 = true;
                    for _ in 0..params {
                        all_i32 &= reader.read::<ValType>().map_err(malformed)? == ValType::I32;
                    }
                    let results = reader.read_var_u32().map_err(malformed)?;
                    cap(
                        results,
                        MAX_FUNC_PARAMS_RESULTS,
                        "too many function results",
                    )?;
                    for _ in 0..results {
                        all_i32 &= reader.read::<ValType>().map_err(malformed)? == ValType::I32;
                    }
                    if all_i32 && results == 1 && matches!(params, 2 | 4) {
                        *arity = params as u8;
                    }
                }
                if !reader.eof() {
                    return Err(invalid("extra bytes in type section"));
                }
            }
            Payload::ImportSection(section) => {
                if section.count() > MAX_IMPORTS {
                    return Err(bad_import("too many imports"));
                }
                for item in section {
                    let import = item.map_err(malformed)?;
                    let arity =
                        capability_arity(import.module, import.name, profile).ok_or_else(|| {
                            bad_import(
                                "import is not in the ToyBoxes capability ABI for this runtime",
                            )
                        })?;
                    match import.ty {
                        TypeRef::Func(idx)
                            if idx < type_count && arities[idx as usize] == arity => {}
                        _ => return Err(bad_import("wrong type for ToyBoxes capability import")),
                    }
                }
            }
            Payload::FunctionSection(section) => {
                cap(section.count(), MAX_FUNCTIONS, "too many functions")?;
            }
            Payload::TableSection(section) => {
                cap(section.count(), 1, "at most one table is allowed")?;
                for item in section {
                    let table = item.map_err(malformed)?;
                    if table.ty.table64
                        || table.ty.shared
                        || !matches!(table.init, TableInit::RefNull)
                    {
                        return Err(invalid(
                            "expected a 32-bit, non-shared table with default initialization",
                        ));
                    }
                    if table.ty.initial > MAX_TABLE_ENTRIES {
                        return Err(Error::new(
                            "E_MEMORY",
                            "initial table exceeds element limit",
                        ));
                    }
                }
            }
            Payload::MemorySection(section) => {
                cap(section.count(), 1, "at most one memory is allowed")?;
                for memory in section {
                    let memory = memory.map_err(malformed)?;
                    if memory.memory64 || memory.shared || memory.page_size_log2.is_some() {
                        return Err(invalid(
                            "expected non-shared Wasm32 memory with 64 KiB pages",
                        ));
                    }
                    if memory.initial > pages {
                        return Err(Error::new(
                            "E_MEMORY",
                            "initial memory exceeds linear memory budget",
                        ));
                    }
                }
            }
            Payload::GlobalSection(section) => {
                cap(section.count(), MAX_GLOBALS, "too many globals")?;
            }
            Payload::ExportSection(section) => {
                cap(section.count(), MAX_EXPORTS, "too many exports")?;
                for item in section {
                    if item.map_err(malformed)?.name.len() > MAX_EXPORT_NAME {
                        return Err(invalid("export name is too long"));
                    }
                }
            }
            Payload::ElementSection(section) => {
                cap(section.count(), MAX_SEGMENTS, "too many element segments")?;
                let mut count = 0_u64;
                for item in section {
                    let item = item.map_err(malformed)?;
                    let n = match item.items {
                        ElementItems::Functions(entries) => entries.count(),
                        ElementItems::Expressions(_, entries) => entries.count(),
                    };
                    count += u64::from(n);
                    if count > MAX_TABLE_ENTRIES {
                        return Err(invalid("total segment elements exceed the item limit"));
                    }
                }
            }
            Payload::DataCountSection { count, .. } => {
                cap(count, MAX_SEGMENTS, "too many data segments")?;
            }
            Payload::DataSection(section) => {
                cap(section.count(), MAX_SEGMENTS, "too many data segments")?;
                let mut bytes = 0_usize;
                for item in section {
                    bytes = bytes
                        .checked_add(item.map_err(malformed)?.data.len())
                        .filter(|&n| n <= MAX_DATA_BYTES)
                        .ok_or_else(|| invalid("total segment data exceed the byte limit"))?;
                }
            }
            Payload::CodeSectionStart { count, size, .. } => {
                cap(count, MAX_FUNCTIONS, "too many function bodies")?;
                cap(size, MAX_CODE_BYTES, "code section exceeds the byte limit")?;
            }
            Payload::CodeSectionEntry(body) => {
                if body.as_bytes().len() > MAX_BODY_BYTES {
                    return Err(invalid("function body exceeds the byte limit"));
                }
                let locals = body.get_locals_reader().map_err(malformed)?;
                cap(
                    locals.get_count(),
                    MAX_LOCALS,
                    "too many local declarations",
                )?;
                let mut total = 0_u32;
                for local in locals {
                    let (n, _) = local.map_err(malformed)?;
                    total = total
                        .checked_add(n)
                        .filter(|&n| n <= MAX_LOCALS)
                        .ok_or_else(|| invalid("too many locals in one function"))?;
                }
                remaining_locals = remaining_locals
                    .checked_sub(total)
                    .ok_or_else(|| invalid("too many locals in this module"))?;
            }
            Payload::CustomSection(_) | Payload::End(_) => {}
            Payload::StartSection { .. } => {
                return Err(invalid("start sections are not allowed; use _start export"));
            }
            _ => return Err(invalid("unsupported WebAssembly section")),
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Spec;
    use crate::{DEFAULT_FUEL, Limits};
    use std::collections::BTreeMap;

    fn spec() -> Spec {
        Spec {
            name: "module".to_owned(),
            entry: "module.wasm".into(),
            runtime: Runtime::Wasm,
            limits: Limits {
                memory: (4 * 1024 * 1024 + PAGE),
                storage: 0,
                cpu: 100,
            },
            fuel: DEFAULT_FUEL,
            env: BTreeMap::new(),
            filesystem: false,
        }
    }

    fn check_wat(wat: &str, spec: &Spec) -> Result<()> {
        check(
            &wat::parse_str(wat).unwrap(),
            spec.settings(),
            spec.runtime.into(),
        )
    }

    #[test]
    fn initial_dimensions_must_fit_before_compilation() {
        let s = spec();
        check_wat("(module (memory 1 2) (table 4096 funcref))", &s).unwrap();
        for wasm in ["(module (memory 2))", "(module (table 4097 funcref))"] {
            assert_eq!(check_wat(wasm, &s).unwrap_err().code, "E_MEMORY");
        }
    }

    #[test]
    fn only_typed_runtime_capabilities_are_admitted() {
        let mut s = spec();
        check_wat(
            r#"(module (import "toyboxes" "log" (func (param i32 i32) (result i32))))"#,
            &s,
        )
        .unwrap();
        for wat in [
            r#"(module (import "example" "print" (func)))"#,
            r#"(module (import "toyboxes" "log" (func (param i32 i64) (result i32))))"#,
            r#"(module (import "toyboxes" "read" (func (param i32 i32) (result i32))))"#,
            r#"(module (import "toyboxes" "source" (func (param i32 i32) (result i32))))"#,
        ] {
            assert_eq!(check_wat(wat, &s).unwrap_err().code, "E_IMPORT");
        }
        for name in ["net_send", "net_recv"] {
            let io = format!(
                r#"(module (import "toyboxes" "{name}" (func (param i32 i32) (result i32))))"#
            );
            for runtime in [Runtime::Wasm, Runtime::Python] {
                s.runtime = runtime;
                assert_eq!(check_wat(&io, &s).unwrap_err().code, "E_IMPORT");
            }
            #[cfg(feature = "connected-io")]
            {
                s.runtime = Runtime::Wasm;
                check(
                    &wat::parse_str(&io).unwrap(),
                    s.settings(),
                    GuestProfile::Connected,
                )
                .unwrap();
            }
        }
        s.runtime = Runtime::Python;
        check_wat(
            r#"(module (import "toyboxes" "source" (func (param i32 i32) (result i32))))"#,
            &s,
        )
        .unwrap();
    }

    #[test]
    fn aggregate_local_budget_is_shared_by_functions() {
        let s = spec();
        let body = format!("(func (local {}))", "i32 ".repeat(MAX_LOCALS as usize));
        let functions = body.repeat((TOTAL_LOCALS / MAX_LOCALS) as usize);
        check_wat(&format!("(module {functions})"), &s).unwrap();
        assert_eq!(
            check_wat(&format!("(module {functions} (func (local i32)))"), &s)
                .unwrap_err()
                .code,
            "E_MODULE"
        );
    }

    #[test]
    fn ordinary_exports_at_shape_limit() {
        let s = spec();
        let mut wat = String::from("(module (func)");
        for i in 0..MAX_EXPORTS {
            wat.push_str(&format!("(export \"use_{i}\" (func 0))"));
        }
        check_wat(&(wat.clone() + ")"), &s).unwrap();
        wat.push_str("(export \"extra\" (func 0)))");
        assert_eq!(check_wat(&wat, &s).unwrap_err().code, "E_MODULE");
    }
}
