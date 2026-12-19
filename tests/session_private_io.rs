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
              (data (i32.const 16) "input2")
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

fn pair_body(primary_len: usize, auxiliary_len: usize, output_len: usize) -> String {
    format!(
        r#"
 (if (i32.ne (call $read (i32.const 0) (i32.const 5) (i32.const 0) (i32.const 0)) (i32.const {primary_len})) (then unreachable))
 (if (i32.ne (call $read (i32.const 16) (i32.const 6) (i32.const 32) (i32.const 4)) (i32.const {auxiliary_len})) (then unreachable))
 (if (i32.ne (call $write (i32.const 5) (i32.const 6) (i32.const 32) (i32.const {output_len})) (i32.const {output_len})) (then unreachable))
 "#
    )
}

#[test]
fn paired_private_io_returns_binary_and_preserves_empty_auxiliary() {
    let lab = Lab::new();
    let session = Session::new(capacity()).unwrap();
    let (mut spec, src) = lab.load(
        r#"
        (if (i32.ne (call $read (i32.const 0) (i32.const 5) (i32.const 32) (i32.const 2)) (i32.const 2)) (then unreachable))
        (if (i32.ne (call $read (i32.const 16) (i32.const 6) (i32.const 34) (i32.const 2)) (i32.const 2)) (then unreachable))
        (if (i32.ne (call $write (i32.const 5) (i32.const 6) (i32.const 32) (i32.const 4)) (i32.const 4)) (then unreachable))
        "#
    );
    spec.limits.storage = 8;
    assert_eq!(
        session
            .run_with_private_io_pair(spec, &[0x24, 0xff], &[0, 0x80])
            .unwrap(),
        [0x24, 0xff, 0, 0x80]
    );
    lab.unchanged(&src, &session);

    let mut primary = vec![0x11; 65_534];
    primary[0] = 0x24;
    let auxiliary = [0, 0xff];
    let (spec, src) = lab.load(&pair_body(primary.len(), auxiliary.len(), auxiliary.len()));
    let input_witness = primary.clone();
    assert_eq!(
        session
            .run_with_private_io_pair(spec, &primary, &auxiliary)
            .unwrap(),
        [0, 0xff]
    );
    assert_eq!(primary, input_witness);
    assert_eq!(auxiliary, [0, 0xff]);
    lab.unchanged(&src, &session);

    let (mut spec, src) = lab.load(&pair_body(2, 0, 0));
    spec.limits.storage = 2;
    assert!(
        session
            .run_with_private_io_pair(spec, &[1, 2], &[])
            .unwrap()
            .is_empty()
    );
    lab.unchanged(&src, &session);
}

#[test]
fn paired_private_io_checks_limits_before_preparation_and_never_returns_failed_output() {
    let lab = Lab::new();
    let session = Session::new(capacity()).unwrap();
    let (spec, src) = lab.load(&pair_body(1, 1, 1));
    let at_cap = vec![0; 65_536];
    for (storage, filesystem, primary, auxiliary, code) in [
        (4, false, &[][..], &[][..], "E_CONFIG"),
        (0, true, &[][..], &[][..], "E_CONFIG"),
        (1, true, &[1][..], &[2][..], "E_SIZE"),
        (capacity().storage, true, &at_cap[..], &[1][..], "E_SIZE"),
    ] {
        let mut absent = spec.clone();
        absent.entry = lab.0.join("absent.wasm");
        absent.limits.storage = storage;
        absent.filesystem = filesystem;
        assert_eq!(
            session
                .run_with_private_io_pair(absent, primary, auxiliary)
                .unwrap_err()
                .code,
            code
        );
        lab.unchanged(&src, &session);
    }
    let mut absent = spec.clone();
    absent.entry = lab.0.join("absent.wasm");
    let too_small = Session::new(Limits {
        memory: 1 << 20,
        ..capacity()
    })
    .unwrap();
    assert_eq!(
        too_small
            .run_with_private_io_pair(absent.clone(), &[1], &[2])
            .unwrap_err()
            .code,
        "E_POOL"
    );
    lab.unchanged(&src, &too_small);
    assert_eq!(
        session
            .run_with_private_io_pair(absent, &[1], &[2])
            .unwrap_err()
            .code,
        "E_IO"
    );
    lab.unchanged(&src, &session);

    let mut tight = spec;
    tight.limits.storage = 2;
    assert_eq!(
        session
            .run_with_private_io_pair(tight, &[1], &[2])
            .unwrap_err()
            .code,
        "E_TRAP"
    );
    lab.unchanged(&src, &session);

    for (body, code) in [
        ("nop".into(), "E_NOT_FOUND"),
        (format!("{} unreachable", pair_body(1, 1, 1)), "E_TRAP"),
    ] {
        let (spec, src) = lab.load(&body);
        assert_eq!(
            session
                .run_with_private_io_pair(spec, &[1], &[2])
                .unwrap_err()
                .code,
            code
        );
        lab.unchanged(&src, &session);
    }
}

#[cfg(feature = "embedded-python")]
#[test]
fn paired_private_io_python_writes_the_last_temperature_delta() {
    assert!(std::env::var_os("TOYBOXES_PYTHON").is_none());
    const A: &[u8; 12] = include_bytes!("../examples/python/freezer-a.bin");
    const B: &[u8; 12] = include_bytes!("../examples/python/freezer-b.bin");
    let lab = Lab::new();
    let limits = Limits {
        memory: 10 << 20,
        storage: 4 << 10,
        cpu: 250,
    };
    let session = Session::new(limits).unwrap();
    let entry = lab.0.join("delta.py");
    let guest = br#"import toyboxes
def last(data):
    if data is None or len(data) != 12:
        raise ValueError("invalid readings")
    n = data[10] | (data[11] << 8)
    if n >= 32768:
        n -= 65536
    return n
early = last(toyboxes.read("input"))
late = last(toyboxes.read("input2"))
delta = late - early
result = bytes([delta & 255, (delta >> 8) & 255])
if toyboxes.write("output", result) != 2:
    raise ValueError("incomplete output")
"#;
    fs::write(&entry, guest).unwrap();
    let spec = Spec {
        name: "sdk-delta".into(),
        entry: entry.clone(),
        runtime: Runtime::Python,
        limits,
        fuel: 100_000_000,
        env: Default::default(),
        filesystem: true,
    };
    let reading = |data: &[u8; 12]| i16::from_le_bytes([data[10], data[11]]);
    let expected = (reading(B) - reading(A)).to_le_bytes();
    assert_eq!(expected, [12, 0]);
    assert_eq!(
        session.run_with_private_io_pair(spec, A, B).unwrap(),
        expected
    );
    assert_eq!(fs::read(entry).unwrap(), guest);
    assert_eq!(fs::read_dir(&lab.0).unwrap().count(), 1);
    assert_eq!(
        session.used(),
        Limits {
            memory: 0,
            storage: 0,
            cpu: 0
        }
    );
}
