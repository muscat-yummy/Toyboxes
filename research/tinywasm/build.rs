#![forbid(unsafe_code)]

use std::path::PathBuf;
use std::{env, fs};
use wasmparser::{Encoding, ExternalKind, Operator, Parser, Payload, RefType};

fn check(bytes: &[u8], has_table: bool, memory_max: Option<u64>, growing: bool) {
    assert!(bytes.len() <= 256, "research fixture grew unexpectedly");
    let mut table = false;
    let mut memory = false;
    let mut exported = false;
    let mut bodies = 0;
    let mut grows = 0;
    let mut copies = 0;
    for parsed in Parser::new(0).parse_all(bytes) {
        match parsed.expect("valid reviewed fixture") {
            Payload::Version {
                num: 1,
                encoding: Encoding::Module,
                ..
            } => {}
            Payload::TypeSection(section) => assert!(section.count() <= 2),
            Payload::FunctionSection(section) => assert!(section.count() <= 2),
            Payload::TableSection(section) => {
                assert!(has_table && section.count() == 1);
                let ty = section.into_iter().next().unwrap().unwrap().ty;
                assert_eq!(ty.element_type, RefType::FUNCREF);
                assert_eq!((ty.initial, ty.maximum), (2, Some(2)));
                assert!(!ty.table64 && !ty.shared);
                table = true;
            }
            Payload::MemorySection(section) => {
                assert!(memory_max.is_some() && section.count() == 1);
                let ty = section.into_iter().next().unwrap().unwrap();
                assert_eq!((ty.initial, ty.maximum), (1, memory_max));
                assert!(!ty.memory64 && !ty.shared && ty.page_size_log2.is_none());
                memory = true;
            }
            Payload::ExportSection(section) => {
                assert_eq!(section.count(), 1);
                let export = section.into_iter().next().unwrap().unwrap();
                assert!(export.name == "run" && export.kind == ExternalKind::Func);
                exported = true;
            }
            Payload::ElementSection(section) => assert!(has_table && section.count() == 1),
            Payload::DataSection(section) => {
                assert!(has_table && section.count() == 1);
                assert_eq!(section.into_iter().next().unwrap().unwrap().data.len(), 12);
            }
            Payload::CodeSectionStart { count, .. } => assert!((1..=2).contains(&count)),
            Payload::CodeSectionEntry(body) => {
                assert!(body.as_bytes().len() <= 128);
                bodies += 1;
                for op in body.get_operators_reader().unwrap() {
                    match op.unwrap() {
                        Operator::MemoryGrow { mem: 0 } => grows += 1,
                        Operator::MemorySize { mem: 0 }
                        | Operator::LocalTee { .. }
                        | Operator::I32Eq
                        | Operator::I32Ne
                            if growing => {}

                        Operator::MemoryCopy {
                            dst_mem: 0,
                            src_mem: 0,
                        } => copies += 1,
                        Operator::Block { .. }
                        | Operator::Br { .. }
                        | Operator::BrIf { .. }
                        | Operator::CallIndirect { .. }
                        | Operator::Else
                        | Operator::End
                        | Operator::I32Add
                        | Operator::I32And
                        | Operator::I32Const { .. }
                        | Operator::I32DivS
                        | Operator::I32GeU
                        | Operator::I32GtS
                        | Operator::I32GtU
                        | Operator::I32Load { .. }
                        | Operator::I32LtS
                        | Operator::I32Mul
                        | Operator::I32Or
                        | Operator::I32Rotl
                        | Operator::I32Store { .. }
                        | Operator::I32Xor
                        | Operator::If { .. }
                        | Operator::LocalGet { .. }
                        | Operator::LocalSet { .. }
                        | Operator::Loop { .. }
                        | Operator::Unreachable => {}
                        _ => panic!("unexpected instruction in a research fixture"),
                    }
                }
            }
            Payload::End(_) => {}
            // No host imports, start functions, custom sections, or other proposals.
            _ => panic!("unexpected section in a research fixture"),
        }
    }
    assert!(exported && table == has_table && memory == memory_max.is_some());
    assert_eq!(bodies, if has_table { 2 } else { 1 });
    assert_eq!(grows, u32::from(growing));
    assert_eq!(copies, u32::from(has_table));
}

fn main() {
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    for (id, source, table, memory, growing) in [
        (
            "calibrate",
            "../inplace-wasm/fixtures/calibrate.wat",
            false,
            None,
            false,
        ),
        (
            "rolling-checksum",
            "../inplace-wasm/fixtures/rolling-checksum.wat",
            false,
            None,
            false,
        ),
        (
            "state-window",
            "../inplace-wasm/fixtures/state-window.wat",
            true,
            Some(1),
            false,
        ),
        ("grow", "fixtures/grow.wat", false, Some(3), true),
    ] {
        println!("cargo:rerun-if-changed={source}");
        let bytes = wat::parse_file(source).expect("assemble reviewed fixture");
        check(&bytes, table, memory, growing);
        fs::write(out.join(format!("{id}.wasm")), bytes).unwrap();
    }
}
