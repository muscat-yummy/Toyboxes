//! Ordinary independent SDK conformance for borrowed Wasm bytes.
use std::{fs, path::PathBuf};
use toyboxes::{Limits, Runtime, Session, Spec, WasmJob};

const HELLO: &[u8] = include_bytes!("../examples/hello.wasm");
const RECEIPT: &[u8] = include_bytes!("../examples/receipt.wasm");
const LIMITS: Limits = Limits {
    memory: 8 << 20,
    storage: 4 << 10,
    cpu: 250,
};
const IDLE: Limits = Limits {
    memory: 0,
    storage: 0,
    cpu: 0,
};

struct OwnedDir(PathBuf);
impl Drop for OwnedDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn borrowed_wasm_matches_known_reports_and_file_backed_receipt() {
    let session = Session::new(LIMITS).unwrap();
    let hello = WasmJob::new("hello", LIMITS);
    assert!(!hello.filesystem);
    assert!(hello.env.is_empty());
    let report = session.run_wasm_bytes(&hello, HELLO, |_, _| false).unwrap();
    assert_eq!(report.name, "hello");
    assert_eq!(report.logs, "Hello, ToyBoxes!\n");
    assert_eq!(report.fuel_used, 70);
    assert_eq!(report.error, None);
    assert_eq!(session.used(), IDLE);

    let mut receipt = WasmJob::new("receipt", LIMITS);
    receipt.filesystem = true;
    receipt.env.insert("BATCH".into(), "batch-042".into());
    let borrowed = session
        .run_wasm_bytes(&receipt, RECEIPT, |_, _| false)
        .unwrap();
    assert_eq!(borrowed.name, "receipt");
    assert_eq!(borrowed.logs, "batch-042");
    assert_eq!(borrowed.fuel_used, 327);
    assert_eq!(borrowed.error, None);
    assert_eq!(session.used(), IDLE);

    let path =
        std::env::temp_dir().join(format!("toyboxes-sdk-byte-parity-{}", std::process::id()));
    fs::create_dir(&path).unwrap();
    let dir = OwnedDir(path);
    let entry = dir.0.join("receipt.wasm");
    fs::write(&entry, RECEIPT).unwrap();
    let spec = Spec {
        name: "receipt".into(),
        entry: entry.clone(),
        runtime: Runtime::Wasm,
        limits: LIMITS,
        fuel: receipt.fuel,
        env: receipt.env,
        filesystem: true,
    };
    let file_backed = session.run(&[spec], |_, _| false).unwrap();
    assert_eq!(file_backed.len(), 1);
    assert_eq!(
        serde_json::to_value(&file_backed[0]).unwrap(),
        serde_json::to_value(borrowed).unwrap()
    );
    assert_eq!(fs::read(entry).unwrap(), RECEIPT);
    assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 1);
    assert_eq!(session.used(), IDLE);
}

#[test]
fn borrowed_wasm_keeps_admission_preflight_fuel_and_cancellation_rules() {
    let session = Session::new(LIMITS).unwrap();
    let mut job = WasmJob::new("hello", LIMITS);
    let oversized = vec![0u8; (2 << 20) + 1];
    let smaller = Session::new(Limits {
        memory: 1 << 20,
        ..LIMITS
    })
    .unwrap();
    assert_eq!(
        smaller
            .run_wasm_bytes(&job, &oversized, |_, _| false)
            .unwrap_err()
            .code,
        "E_POOL"
    );
    assert_eq!(smaller.used(), IDLE);
    assert_eq!(
        session
            .run_wasm_bytes(&job, &oversized, |_, _| false)
            .unwrap_err()
            .code,
        "E_SIZE"
    );
    assert_eq!(session.used(), IDLE);

    for (wat, code) in [
        (
            r#"(module (memory 129) (func (export "_start")))"#,
            "E_MEMORY",
        ),
        (
            r#"(module (import "example" "clock" (func)) (func (export "_start")))"#,
            "E_IMPORT",
        ),
    ] {
        let bytes = wat::parse_str(wat).unwrap();
        assert_eq!(
            session
                .run_wasm_bytes(&job, &bytes, |_, _| false)
                .unwrap_err()
                .code,
            code
        );
        assert_eq!(session.used(), IDLE);
    }

    let mut seen = Vec::new();
    let stopped = session
        .run_wasm_bytes(&job, HELLO, |name, fuel| {
            seen.push((name.to_owned(), fuel));
            true
        })
        .unwrap();
    assert_eq!(seen, [("hello".to_owned(), 0)]);
    assert_eq!(stopped.error.unwrap().code, "E_STOPPED");
    assert!(stopped.logs.is_empty());
    assert_eq!(stopped.fuel_used, 0);
    assert_eq!(session.used(), IDLE);

    job.fuel = 1;
    let low = session.run_wasm_bytes(&job, HELLO, |_, _| false).unwrap();
    assert_eq!(low.error.unwrap().code, "E_FUEL");
    assert!(low.logs.is_empty());
    assert!(low.fuel_used <= 1);
    assert_eq!(session.used(), IDLE);
}
