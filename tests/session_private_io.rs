//! Exercise the public SDK using only owned, finite guest fixtures.
use std::{
    fs,
    path::PathBuf,
    sync::atomic::{AtomicUsize, Ordering},
};
use toyboxes::{Limits, Runtime, Session, Spec};

struct Lab(PathBuf);
impl Lab {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "toyboxes-sdk-private-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).unwrap();
        Self(path)
    }

    fn load(&self, body: &str) -> (Spec, Vec<u8>) {
        let entry = self.0.join("fixture.wasm");
        let data = wat::parse_str(format!(
            r#"(module
              (import "toyboxes" "read" (func $read (param i32 i32 i32 i32) (result i32)))
              (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
              (memory (export "memory") 1 1)
              (data (i32.const 0) "inputoutput")
              (func (export "_start") {body}))"#
        ))
        .unwrap();
        fs::write(&entry, &data).unwrap();
        (
            Spec {
                name: "sdk-fixture".into(),
                entry,
                runtime: Runtime::Wasm,
                limits: capacity(),
                fuel: 100_000,
                env: Default::default(),
                filesystem: true,
            },
            data,
        )
    }

    fn unchanged(&self, expected: &[u8], session: &Session) {
        assert_eq!(fs::read(self.0.join("fixture.wasm")).unwrap(), expected);
        assert_eq!(fs::read_dir(&self.0).unwrap().count(), 1);
        assert_eq!(
            session.used(),
            Limits {
                memory: 0,
                storage: 0,
                cpu: 0
            }
        );
    }
}
impl Drop for Lab {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn capacity() -> Limits {
    Limits {
        memory: 8 << 20,
        storage: 128 << 10,
        cpu: 250,
    }
}

const SWAP: &str = r#"
 (if (i32.ne (call $read (i32.const 0) (i32.const 5) (i32.const 16) (i32.const 2)) (i32.const 2)) (then unreachable))
 (i32.store8 (i32.const 18) (i32.load8_u (i32.const 17)))
 (i32.store8 (i32.const 19) (i32.load8_u (i32.const 16)))
 (if (i32.ne (call $write (i32.const 5) (i32.const 6) (i32.const 18) (i32.const 2)) (i32.const 2)) (then unreachable))
"#;

#[test]
fn private_io_round_trips_binary_and_empty_inputs_on_same_session() {
    let lab = Lab::new();
    let session = Session::new(capacity()).unwrap();
    let (spec, source) = lab.load(SWAP);
    let input = [0, 0xff];
    assert_eq!(
        session.run_with_private_io(spec, &input).unwrap(),
        [0xff, 0]
    );
    assert_eq!(input, [0, 0xff]);
    lab.unchanged(&source, &session);

    let (spec, source) = lab.load(
        "(if (i32.ne (call $read (i32.const 0) (i32.const 5) (i32.const 0) (i32.const 0)) (i32.const 0)) (then unreachable))
         (if (i32.ne (call $write (i32.const 5) (i32.const 6) (i32.const 16) (i32.const 0)) (i32.const 0)) (then unreachable))"
    );
    assert!(session.run_with_private_io(spec, &[]).unwrap().is_empty());
    lab.unchanged(&source, &session);
}

#[test]
fn private_io_errors_never_return_output_or_keep_a_lease() {
    let lab = Lab::new();
    let session = Session::new(capacity()).unwrap();
    let (spec, source) = lab.load(SWAP);
    let input = [0, 0xff];
    for (storage, filesystem, data, code) in [
        (capacity().storage, false, &input[..], "E_CONFIG"),
        (0, true, &[][..], "E_CONFIG"),
        (1, true, &input[..], "E_SIZE"),
        (3, true, &input[..], "E_TRAP"),
    ] {
        let mut case = spec.clone();
        case.limits.storage = storage;
        case.filesystem = filesystem;
        assert_eq!(
            session.run_with_private_io(case, data).unwrap_err().code,
            code
        );
        lab.unchanged(&source, &session);
    }
    assert_eq!(
        session
            .run_with_private_io(spec, &vec![0; 65537])
            .unwrap_err()
            .code,
        "E_SIZE"
    );
    lab.unchanged(&source, &session);
    for (body, code) in [
        ("nop".into(), "E_NOT_FOUND"),
        (format!("{SWAP} unreachable"), "E_TRAP"),
    ] {
        let (spec, source) = lab.load(&body);
        assert_eq!(
            session.run_with_private_io(spec, &input).unwrap_err().code,
            code
        );
        lab.unchanged(&source, &session);
    }
}
