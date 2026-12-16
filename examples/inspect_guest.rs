//! Bounded, offline structural inspection of a core Wasm artifact.
//! Run: cargo run --locked --example inspect_guest -- path/to/guest.wasm
//! Does not validate instructions, instantiate a module, or run any guest.
#![forbid(unsafe_code)]

use serde::Serialize;
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::Path;
use wasmparser::{
    BinaryReader, ElementItems, Encoding, ExternalKind, MemoryType, Parser, Payload, TableType,
    TypeRef, ValType,
};

const MAX_BYTES: usize = 32 << 20;
const MAX_LIST: usize = 64;
const MAX_NAME: usize = 96;
type Result<T> = std::result::Result<T, String>;

#[derive(Default, Serialize)]
struct Shape {
    module_bytes: usize,
    type_sections: Types,
    imports: usize,
    import_examples: Vec<Import>,
    exports: usize,
    export_examples: Vec<Export>,
    largest_export_name_bytes: usize,
    defined_functions: usize,
    defined_globals: usize,
    tags: usize,
    tables: Tables,
    memories: Memories,
    start_section: bool,
    elements: Elements,
    code: Code,
    data: Data,
    custom: Custom,
}

#[derive(Default, Serialize)]
struct Types {
    entries: usize,
    // None means the section did not consist of plain, non-GC function types.
    max_function_parameters: Option<u32>,
    max_function_results: Option<u32>,
}

#[derive(Serialize)]
struct Import {
    module: String,
    name: String,
    kind: &'static str,
    function_type_index: Option<u32>,
}

#[derive(Serialize)]
struct Export {
    name: String,
    kind: &'static str,
    index: u32,
}

#[derive(Default, Serialize)]
struct Memories {
    defined: usize,
    imported: usize,
    max_initial_pages: u64,
    max_initial_bytes: u64,
    max_declared_limit_pages: Option<u64>,
    without_maximum: usize,
    initial_bytes_overflow: bool,
    custom_page_sizes: bool,
    memory64: bool,
    shared: bool,
}

impl Memories {
    fn observe(&mut self, mem: MemoryType) {
        self.max_initial_pages = self.max_initial_pages.max(mem.initial);
        if let Some(max) = mem.maximum {
            self.max_declared_limit_pages =
                Some(self.max_declared_limit_pages.unwrap_or_default().max(max));
        } else {
            self.without_maximum += 1;
        }
        self.custom_page_sizes |= mem.page_size_log2.is_some();
        self.memory64 |= mem.memory64;
        self.shared |= mem.shared;
        let bytes = 1_u64
            .checked_shl(mem.page_size_log2.unwrap_or(16))
            .and_then(|page| page.checked_mul(mem.initial));

        if let Some(bytes) = bytes {
            self.max_initial_bytes = self.max_initial_bytes.max(bytes);
        } else {
            self.initial_bytes_overflow = true;
        }
    }
}

#[derive(Default, Serialize)]
struct Tables {
    defined: usize,
    imported: usize,
    max_initial_elements: u64,
    max_declared_limit_elements: Option<u64>,
    without_maximum: usize,
    non_default_initializer: bool,
    table64: bool,
    shared: bool,
}

impl Tables {
    fn observe(&mut self, table: TableType) {
        self.max_initial_elements = self.max_initial_elements.max(table.initial);
        if let Some(max) = table.maximum {
            self.max_declared_limit_elements = Some(
                self.max_declared_limit_elements
                    .unwrap_or_default()
                    .max(max),
            );
        } else {
            self.without_maximum += 1;
        }
        self.table64 |= table.table64;
        self.shared |= table.shared;
    }
}

#[derive(Default, Serialize)]
struct Elements {
    segments: usize,
    entries: u64,
}

#[derive(Default, Serialize)]
struct Code {
    // Section size as seen by the ToyBoxes preflight CodeSectionStart check.
    bytes_excluding_count: usize,
    bodies: usize,
    largest_body_bytes: usize,
    max_local_groups: u32,
    max_locals: u64,
    total_locals: u64,
}

#[derive(Default, Serialize)]
struct Data {
    segments: usize,
    payload_bytes: usize,
}

#[derive(Default, Serialize)]
struct Custom {
    sections: usize,
    bytes: usize,
}

fn static_read(path: &Path) -> Result<Vec<u8>> {
    let open_error = |_| "could not open regular input file".to_owned();
    if !fs::symlink_metadata(path).map_err(open_error)?.is_file() {
        return Err("expected a regular input file, not a link or device".into());
    }
    let mut file = File::open(path).map_err(open_error)?;
    let meta = file.metadata().map_err(open_error)?;
    if !meta.is_file() {
        return Err("expected a regular input file".into());
    }
    let len = usize::try_from(meta.len())
        .ok()
        .filter(|&len| len <= MAX_BYTES)
        .ok_or("input exceeds the 32 MiB inspection cap")?;
    let mut data = Vec::new();
    data.try_reserve_exact(len)
        .map_err(|_| "input buffer allocation failed")?;
    data.resize(len, 0);
    file.read_exact(&mut data)
        .map_err(|_| "input changed during read")?;
    if file.read(&mut [0u8]).map_err(|_| "input read failed")? != 0 {
        return Err("input changed during read".into());
    }
    Ok(data)
}

fn malformed(err: wasmparser::BinaryReaderError) -> String {
    format!("cannot parse core Wasm metadata at byte {}", err.offset())
}

fn label(s: &str) -> String {
    // Do not allow untrusted names to contain literal control sequences or
    // directional marks. The short ASCII display labels are escaped again by JSON.
    let mut out = String::new();
    for &x in s.as_bytes().iter().take(MAX_NAME) {
        if x.is_ascii_alphanumeric() || matches!(x, b'_' | b'.' | b'-' | b'$') {
            out.push(char::from(x));
        } else {
            use std::fmt::Write as _;
            write!(out, "\\x{x:02x}").expect("writing to a String cannot fail");
        }
    }
    if s.len() > MAX_NAME {
        out.push_str("...");
    }
    out
}

fn kind(kind: ExternalKind) -> &'static str {
    match kind {
        ExternalKind::Func => "function",
        ExternalKind::Table => "table",
        ExternalKind::Memory => "memory",
        ExternalKind::Global => "global",
        ExternalKind::Tag => "tag",
    }
}

fn inspect(bytes: &[u8]) -> Result<Shape> {
    if bytes.len() > MAX_BYTES {
        return Err("input exceeds the 32 MiB inspection cap".into());
    }
    let mut shape = Shape {
        module_bytes: bytes.len(),
        ..Shape::default()
    };
    for payload in Parser::new(0).parse_all(bytes) {
        match payload.map_err(malformed)? {
            Payload::Version {
                num: 1,
                encoding: Encoding::Module,
                ..
            } => {}
            Payload::Version { .. } => return Err("expected a core WebAssembly 1 module".into()),
            Payload::TypeSection(section) => {
                shape.type_sections.entries = section.count() as usize;
                // A borrowed reader avoids constructing arbitrarily large type
                // vectors. Skip GC/recursive groups rather than expanding them.
                let pos = section.original_position();
                let range = pos..section.range().end;
                let mut ty = BinaryReader::new(
                    bytes.get(range).ok_or("type section range is invalid")?,
                    pos,
                );
                let mut plain = true;
                let (mut max_params, mut max_results) = (0, 0);
                for _ in 0..section.count() {
                    if ty.read_u8().map_err(malformed)? != 0x60 {
                        plain = false;
                        break;
                    }
                    let (mut params, mut results) = (0, 0);
                    for count in [&mut params, &mut results] {
                        *count = ty.read_var_u32().map_err(malformed)?;
                        for _ in 0..*count {
                            let _ = ty.read::<ValType>().map_err(malformed)?;
                        }
                    }
                    max_params = max_params.max(params);
                    max_results = max_results.max(results);
                }
                if plain {
                    if !ty.eof() {
                        return Err("trailing bytes in plain function types".into());
                    }
                    shape.type_sections.max_function_parameters = Some(max_params);
                    shape.type_sections.max_function_results = Some(max_results);
                }
            }
            Payload::ImportSection(section) => {
                shape.imports = section.count() as usize;
                for entry in section {
                    let import = entry.map_err(malformed)?;
                    let (desc, index) = match import.ty {
                        TypeRef::Func(idx) => ("function", Some(idx)),
                        TypeRef::Table(table) => {
                            shape.tables.imported += 1;
                            shape.tables.observe(table);
                            ("table", None)
                        }
                        TypeRef::Memory(memory) => {
                            shape.memories.imported += 1;
                            shape.memories.observe(memory);
                            ("memory", None)
                        }
                        TypeRef::Global(_) => ("global", None),
                        TypeRef::Tag(_) => ("tag", None),
                    };
                    if shape.import_examples.len() < MAX_LIST {
                        shape.import_examples.push(Import {
                            module: label(import.module),
                            name: label(import.name),
                            kind: desc,
                            function_type_index: index,
                        });
                    }
                }
            }
            Payload::ExportSection(section) => {
                shape.exports = section.count() as usize;
                for entry in section {
                    let export = entry.map_err(malformed)?;
                    shape.largest_export_name_bytes =
                        shape.largest_export_name_bytes.max(export.name.len());
                    if shape.export_examples.len() < MAX_LIST {
                        shape.export_examples.push(Export {
                            name: label(export.name),
                            kind: kind(export.kind),
                            index: export.index,
                        });
                    }
                }
            }
            Payload::FunctionSection(section) => shape.defined_functions = section.count() as usize,
            Payload::GlobalSection(section) => shape.defined_globals = section.count() as usize,
            Payload::TagSection(section) => shape.tags = section.count() as usize,
            Payload::TableSection(section) => {
                shape.tables.defined = section.count() as usize;
                for table in section {
                    let table = table.map_err(malformed)?;
                    shape.tables.observe(table.ty);
                    shape.tables.non_default_initializer |=
                        !matches!(table.init, wasmparser::TableInit::RefNull);
                }
            }
            Payload::MemorySection(section) => {
                shape.memories.defined = section.count() as usize;
                for mem in section {
                    shape.memories.observe(mem.map_err(malformed)?);
                }
            }
            Payload::StartSection { .. } => shape.start_section = true,
            Payload::ElementSection(section) => {
                shape.elements.segments = section.count() as usize;
                for element in section {
                    let entries = match element.map_err(malformed)?.items {
                        ElementItems::Functions(items) => items.count(),
                        ElementItems::Expressions(_, items) => items.count(),
                    };
                    shape.elements.entries += u64::from(entries);
                }
            }
            Payload::CodeSectionStart { count, size, .. } => {
                shape.code.bodies = count as usize;
                shape.code.bytes_excluding_count = size as usize;
            }
            Payload::CodeSectionEntry(body) => {
                shape.code.largest_body_bytes =
                    shape.code.largest_body_bytes.max(body.as_bytes().len());
                let locals = body.get_locals_reader().map_err(malformed)?;
                shape.code.max_local_groups = shape.code.max_local_groups.max(locals.get_count());
                let mut count = 0;
                for item in locals {
                    let (group, _) = item.map_err(malformed)?;
                    count += u64::from(group);
                }
                shape.code.max_locals = shape.code.max_locals.max(count);
                shape.code.total_locals += count;
            }
            Payload::DataSection(section) => {
                shape.data.segments = section.count() as usize;
                for item in section {
                    shape.data.payload_bytes += item.map_err(malformed)?.data.len();
                }
            }
            Payload::CustomSection(section) => {
                shape.custom.sections += 1;
                shape.custom.bytes += section.data().len();
            }
            _ => {}
        }
    }
    Ok(shape)
}

fn run() -> Result<()> {
    let mut args = std::env::args_os().skip(1);
    let path = args.next().ok_or("usage: inspect_guest PATH.wasm")?;
    if args.next().is_some() {
        return Err("usage: inspect_guest PATH.wasm".into());
    }
    let input = static_read(Path::new(&path))?;
    let shape = inspect(&input)?;
    let mut output = io::stdout().lock();
    serde_json::to_writer_pretty(&mut output, &shape)
        .map_err(|_| "could not write inspection JSON")?;
    output
        .write_all(b"\n")
        .map_err(|_| "could not write output")?;
    Ok(())
}

fn main() -> std::process::ExitCode {
    match run() {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("inspection failed: {error}");
            std::process::ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inspect_pinned_pocketpy() {
        let bytes = include_bytes!("../runtimes/python/pocketpy.wasm");
        let shape = inspect(bytes).unwrap();
        assert_eq!(shape.module_bytes, bytes.len());
        assert!(shape.module_bytes < 2 << 20);
        assert_eq!(shape.imports, 5);
        assert!(shape.import_examples.iter().all(|i| i.module == "toyboxes"));
        assert!((1..=4096).contains(&shape.defined_functions));
        assert_eq!(shape.memories.defined, 1);
        assert!(shape.memories.max_initial_bytes <= 4 * 1024 * 1024);
        assert!(shape.code.largest_body_bytes < 64 * 1024);
        assert!(shape.code.total_locals <= 65_536);
        assert!(shape.tables.max_initial_elements <= 4096);
        assert!(shape.export_examples.iter().any(|e| e.name == "_start"));
        assert!(!shape.start_section);
    }

    #[test]
    fn ordinary_fixture_has_counted_code_data_and_typed_imports() {
        let bytes = wat::parse_str(
            r#"(module
          (import "env" "say" (func $say (param i32) (result i32)))
          (memory (export "memory") 2 3)
          (table 2 funcref)
          (data (i32.const 0) "abc")
          (func (export "_start") (local i32 i32) i32.const 0 call $say drop)
        )"#,
        )
        .unwrap();
        let shape = inspect(&bytes).unwrap();
        assert_eq!(shape.import_examples[0].function_type_index, Some(0));
        assert_eq!(shape.type_sections.max_function_parameters, Some(1));
        assert_eq!(shape.defined_functions, 1);
        assert_eq!(shape.code.total_locals, 2);
        assert_eq!(shape.data.payload_bytes, 3);
        assert_eq!(shape.memories.max_initial_pages, 2);
    }

    #[test]
    fn metadata_remains_bounded_and_visible_above_engine_binary_cap() {
        let mut wat = r#"(module (@custom "padding" ""#.to_owned();
        wat += &"x".repeat(2 << 20);
        wat += r#"") (func) "#;
        for i in 0..80 {
            use std::fmt::Write as _;
            writeln!(wat, "(export \"name_{}_{i}\" (func 0))", "a".repeat(120)).unwrap();
        }
        wat += ")";
        let bytes = wat::parse_str(wat).unwrap();
        let shape = inspect(&bytes).unwrap();
        assert!(shape.module_bytes > 2 << 20);
        assert_eq!(shape.exports, 80);
        assert_eq!(shape.custom.sections, 1);
        assert_eq!(shape.custom.bytes, 2 << 20);
        assert_eq!(shape.export_examples.len(), MAX_LIST);
        assert!(
            shape
                .export_examples
                .iter()
                .all(|e| e.name.ends_with("..."))
        );
        assert_eq!(label("\u{001B}[0 é"), r"\x1b\x5b0\x20\xc3\xa9");
    }
}
