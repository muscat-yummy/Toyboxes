use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::ffi::OsStr;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use toyboxes::Limits;

const SENTINEL: &str = "private-witness-marker";

struct Project(PathBuf);
impl Project {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-check-wasm-{}-{}-{SENTINEL}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }

    fn fixture(&self, wat: &str) -> PathBuf {
        fs::write(self.0.join("entry.wasm"), wat::parse_str(wat).unwrap()).unwrap();
        let config = self.0.join("entry.toybox");
        fs::write(
            &config,
            format!(
                "name = \"{SENTINEL}\"\nentry = \"entry.wasm\"\nmemory = \"8MiB\"\nstorage = \"0B\"\nfilesystem = \"none\"\n[env]\nPRIVATE = \"{SENTINEL}\"\n"
            ),
        )
        .unwrap();
        config
    }

    fn command(&self, home: &OsStr, args: &[&OsStr]) -> Output {
        Command::new(env!("CARGO_BIN_EXE_toyboxes"))
            .args(args)
            .env("TOYBOXES_HOME", home)
            .env(
                "TOYBOXES_PYTHON",
                self.0.join("invalid-python-override.wasm"),
            )
            .stdin(Stdio::null())
            .output()
            .unwrap()
    }

    fn check(&self, home: &OsStr, manifest: &Path, json: bool) -> Output {
        let mut args = vec![OsStr::new("check-wasm"), manifest.as_os_str()];
        if json {
            args.push(OsStr::new("--json"));
        }
        self.command(home, &args)
    }
}
impl Drop for Project {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn envelope(out: &Output, code: i32) -> Value {
    assert_eq!(out.status.code(), Some(code), "{out:?}");
    assert!(out.stderr.is_empty(), "{out:?}");
    serde_json::from_slice(&out.stdout).unwrap()
}
fn success(out: &Output) {
    assert_eq!(
        envelope(out, 0),
        json!({"ok":true, "data":{"schema_version":1, "scope":"wasm_preparation", "runtime":"wasm"}})
    );
}

fn snapshot(root: &Path) -> BTreeMap<PathBuf, (Vec<u8>, std::time::SystemTime)> {
    fs::read_dir(root)
        .unwrap()
        .map(|f| {
            let path = f.unwrap().path();
            (
                path.file_name().unwrap().into(),
                (
                    fs::read(&path).unwrap(),
                    path.metadata().unwrap().modified().unwrap(),
                ),
            )
        })
        .collect()
}

#[test]
fn shipped_examples_and_valid_trapping_body_are_prepared_without_executing() {
    let p = Project::new();
    let absent = p.0.join("absent");
    for path in ["examples/hello.toybox", "examples/receipt.toybox"] {
        success(&p.check(absent.as_os_str(), Path::new(path), true));
    }
    let manifest = p.fixture(r#"(module (func (export "_start") unreachable))"#);
    let inputs = snapshot(&p.0);
    let text = p.check(OsStr::new(""), &manifest, false);
    assert_eq!(text.status.code(), Some(0));
    assert_eq!(
        text.stdout,
        b"Wasm preparation checks passed; guest not instantiated or run\n"
    );
    assert!(text.stderr.is_empty());
    success(&p.check(absent.as_os_str(), &manifest, true));
    assert!(!absent.exists());
    assert_eq!(snapshot(&p.0), inputs);

    let pool = p.0.join("pool");
    // Wait for the initializing process to exit before taking the witness lock.
    let init = p.command(
        pool.as_os_str(),
        &[OsStr::new("init"), OsStr::new("--json")],
    );
    assert_eq!(
        envelope(&init, 0),
        json!({"ok":true, "data":Limits::pool_default()})
    );
    let before = snapshot(&pool);
    let lock = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(pool.join("pool.lock"))
        .unwrap();
    lock.try_lock().unwrap();
    success(&p.check(pool.as_os_str(), &manifest, true));
    drop(lock);
    assert_eq!(snapshot(&pool), before);
}

fn failure(p: &Project, manifest: &Path, code: &str) {
    let absent = p.0.join("absent");
    let out = p.check(absent.as_os_str(), manifest, true);
    let value = envelope(&out, 1);
    assert_eq!(value["ok"], false);
    let message = match code {
        "E_IMPORT" => "Wasm import is not allowed or does not match the ToyBoxes ABI",
        "E_ENTRY" => "Wasm exports do not match the ToyBoxes entry ABI",
        "E_MEMORY" => "Wasm memory or table declaration exceeds a preparation limit",
        "E_MODULE" => "Wasm module did not pass preparation checks",
        "E_CONFIG" => "check-wasm requires an ordinary Wasm manifest",
        "E_IO" => "manifest settings or entry metadata check failed",
        _ => panic!("unhandled test case"),
    };
    assert_eq!(
        value,
        json!({"ok":false, "error":{"code":code, "message":message}}),
        "{out:?}"
    );
    assert!(value.get("data").is_none());
    let raw = std::str::from_utf8(&out.stdout).unwrap();
    assert!(!raw.contains(SENTINEL));
    assert!(!raw.contains("entry.wasm"));
    assert!(!raw.contains("invalid-python-override"));
    assert!(!absent.exists());
}

#[test]
fn denies_ordinary_out_of_profile_modules_without_exposing_input() {
    let p = Project::new();
    for (wat, code) in [
        (
            r#"(module (func (export "_start") i32.const 0))"#,
            "E_MODULE",
        ),
        (
            r#"(module (func (export "private-witness-marker")))"#,
            "E_ENTRY",
        ),
        (
            r#"(module (func (export "_start") (param i32)))"#,
            "E_ENTRY",
        ),
        (
            r#"(module (memory (export "memory") 65) (func (export "_start")))"#,
            "E_MEMORY",
        ),
        (
            r#"(module (import "private-witness-marker" "unavailable" (func)) (func (export "_start")))"#,
            "E_IMPORT",
        ),
    ] {
        let manifest = p.fixture(wat);
        let inputs = snapshot(&p.0);
        failure(&p, &manifest, code);
        assert_eq!(snapshot(&p.0), inputs);
    }
}

#[test]
fn config_and_usage_refusals_do_not_load_an_override_or_create_a_pool() {
    let p = Project::new();
    let absent = p.0.join("absent");
    let manifest = p.0.join("python.toybox");
    fs::write(p.0.join("main.py"), "print('must not be run')\n").unwrap();
    fs::write(&manifest, "entry = \"main.py\"\nruntime = \"python\"\n").unwrap();
    failure(&p, &manifest, "E_CONFIG");
    let not_found = p.0.join("missing.toybox");
    failure(&p, &not_found, "E_IO");
    for args in [
        vec![OsStr::new("check-wasm"), OsStr::new("--json")],
        vec![
            OsStr::new("check-wasm"),
            manifest.as_os_str(),
            OsStr::new("--bogus"),
            OsStr::new("--json"),
        ],
        vec![
            OsStr::new("--json"),
            OsStr::new("check-wasm"),
            manifest.as_os_str(),
            OsStr::new("--json"),
        ],
    ] {
        let value = envelope(&p.command(absent.as_os_str(), &args), 2);
        assert_eq!(value["error"]["code"], "E_USAGE");
        assert!(value.get("data").is_none());
    }
    assert!(!absent.exists());
}
