#![forbid(unsafe_code)]

use std::fs;
use std::path::{Path, PathBuf};
use wasmparser::{Encoding, ExternalKind, Parser, Payload, RefType};

fn check(bytes: &[u8], stateful: bool) {
    assert!(bytes.len() <= 256, "research fixture grew unexpectedly");
    let mut table = false;
    let mut memory = false;
    let mut exported = false;
    let mut bodies = 0;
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
                assert!(stateful && section.count() == 1);
                let ty = section.into_iter().next().unwrap().unwrap().ty;
                assert_eq!(ty.element_type, RefType::FUNCREF);
                assert_eq!((ty.initial, ty.maximum), (2, Some(2)));
                assert!(!ty.table64 && !ty.shared);
                table = true;
            }
            Payload::MemorySection(section) => {
                assert!(stateful && section.count() == 1);
                let ty = section.into_iter().next().unwrap().unwrap();
                assert_eq!((ty.initial, ty.maximum), (1, Some(1)));
                assert!(!ty.memory64 && !ty.shared && ty.page_size_log2.is_none());
                memory = true;
            }
            Payload::ExportSection(section) => {
                assert_eq!(section.count(), 1);
                let export = section.into_iter().next().unwrap().unwrap();
                assert!(export.name == "run" && export.kind == ExternalKind::Func);
                exported = true;
            }
            Payload::ElementSection(section) => assert!(stateful && section.count() == 1),
            Payload::DataSection(section) => {
                assert!(stateful && section.count() == 1);
                assert_eq!(section.into_iter().next().unwrap().unwrap().data.len(), 12);
            }
            Payload::CodeSectionStart { count, .. } => assert!((1..=2).contains(&count)),
            Payload::CodeSectionEntry(body) => {
                assert!(body.as_bytes().len() <= 128);
                bodies += 1;
            }
            Payload::End(_) => {}
            // Imports, start functions and other proposals are not part of the corpus.
            _ => panic!("unexpected section in a research fixture"),
        }
    }
    assert!(exported && table == stateful && memory == stateful);
    assert_eq!(bodies, if stateful { 2 } else { 1 });
}

fn main() {
    let out = PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
    for fixture in ["calibrate", "rolling-checksum", "state-window"] {
        let name = format!("{fixture}.wat");
        let file = Path::new("fixtures").join(&name);
        println!("cargo:rerun-if-changed=fixtures/{name}");
        let bytes = wat::parse_file(file).expect("assemble a reviewed research fixture");
        check(&bytes, fixture == "state-window");
        fs::write(out.join(format!("{fixture}.wasm")), bytes).unwrap();
    }
}
