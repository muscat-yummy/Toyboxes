//! End-to-end tests of the actual Wasm interpreter guest and the CLI.
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};

struct Case(PathBuf);

impl Case {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-language-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }

    fn script(&self, body: impl AsRef<[u8]>) -> PathBuf {
        let entry = self.0.join("example.py");
        fs::write(&entry, body).unwrap();
        entry
    }

    fn run(&self, entry: &Path, extra: &[&str], guest: Option<&Path>) -> Value {
        let mut cli = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        cli.env_remove("TOYBOXES_PYTHON")
            .env("TOYBOXES_HOME", self.0.join("pool"))
            .env("HOST_ONLY", "not inherited");
        if let Some(file) = guest {
            cli.env("TOYBOXES_PYTHON", file);
        }
        let result = cli
            .arg("run")
            .arg(entry)
            .args(["--json", "--cpu", "1core"])
            .args(extra)
            .output()
            .unwrap();
        let response: Value = serde_json::from_slice(&result.stdout).unwrap();
        assert_eq!(response["ok"], result.status.success(), "{response}");
        response
    }
}
impl Drop for Case {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

const PACK: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/runtimes/python/pocketpy.wasm");

#[test]
fn manifest_configures_the_private_report() {
    let lab = Case::new();
    let entry = Path::new("examples/python/report.toybox");
    let default = lab.run(entry, &[], None);
    let result = if cfg!(feature = "embedded-python") {
        default
    } else {
        assert_eq!(default["error"]["code"], "E_PYTHON_RUNTIME");
        lab.run(entry, &[], Some(Path::new(PACK)))
    };
    assert_eq!(result["ok"], true, "{result}");
    assert_eq!(result["data"][0]["logs"], "Above 34 : [37]\n");
}

#[test]
fn explicit_guest_has_no_host_environment_or_native_imports() {
    let lab = Case::new();
    let entry = lab.script(
        "import toyboxes\nassert toyboxes.env('HOST_ONLY') is None\n\
         assert toyboxes.read('missing') is None\n\
         assert toyboxes.write('a', b'') == 0\nassert toyboxes.read('a') == b''\n\
         print('こんにちは')\nimport os\n",
    );
    let result = lab.run(&entry, &[], Some(Path::new(PACK)));
    assert_eq!(result["error"]["code"], "E_TRAP", "{result}");
    let text = result["data"][0]["logs"].as_str().unwrap();
    assert!(
        text.starts_with("こんにちは\n") && text.contains("ImportError"),
        "{text}"
    );
}

#[test]
fn no_interpreter_fallback_on_bad_inputs() {
    let lab = Case::new();
    for bytes in [&b"print(1)\0"[..], &b"\xff"[..]] {
        let result = lab.run(&lab.script(bytes), &[], None);
        assert_eq!(result["error"]["code"], "E_SOURCE");
    }
    let entry = lab.script("print(1)");
    let result = lab.run(&entry, &[], Some(Path::new("relative.wasm")));
    assert_eq!(result["error"]["code"], "E_PYTHON_RUNTIME");
    // A source file is never interpreted as a command or host executable.
    let result = lab.run(&entry, &[], Some(&entry));
    assert_eq!(result["error"]["code"], "E_MODULE");
    let other = Path::new(env!("CARGO_MANIFEST_DIR")).join("examples/hello.wasm");
    let result = lab.run(&entry, &[], Some(&other));
    assert_eq!(result["error"]["code"], "E_IMPORT", "{result}");
}

#[test]
fn python_loops_share_the_lifetime_fuel_budget() {
    let lab = Case::new();
    let entry = lab.script("print('ready')\nwhile True:\n    pass\n");
    let result = lab.run(&entry, &["--fuel", "20000000"], Some(Path::new(PACK)));
    assert_eq!(result["error"]["code"], "E_FUEL", "{result}");
    assert_eq!(result["data"][0]["logs"], "ready\n");
    assert!(result["data"][0]["fuel_used"].as_u64().unwrap() <= 20_000_000);
}
