//! Ordinary CLI update in a private pool; no catalogue fixture mutation.
use serde_json::{Value, json};
use std::{fs, path::PathBuf, process::Command};

struct Lab(PathBuf);
impl Drop for Lab {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}
impl Lab {
    fn run(&self, args: &[&str], status: i32) -> Value {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        cmd.current_dir(&self.0)
            .env_clear()
            .env("PATH", "")
            .env("TOYBOXES_HOME", self.0.join("pool"))
            .args(args)
            .arg("--json");
        #[cfg(windows)]
        for key in ["SystemRoot", "WINDIR"] {
            if let Some(value) = std::env::var_os(key) {
                cmd.env(key, value);
            }
        }
        let out = cmd.output().unwrap();
        assert_eq!(out.status.code(), Some(status), "{args:?}: {out:?}");
        assert!(out.stderr.is_empty());
        let value: Value = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(value["ok"], status == 0);
        value
    }
    fn snapshot(&self) -> Vec<(String, Vec<u8>)> {
        let mut data: Vec<_> = fs::read_dir(self.0.join("pool"))
            .unwrap()
            .map(|entry| {
                let entry = entry.unwrap();
                (
                    entry.file_name().into_string().unwrap(),
                    fs::read(entry.path()).unwrap(),
                )
            })
            .collect();
        data.sort();
        data
    }
    fn manifest(&self, file: &str, name: &str, entry: &str, memory: &str) {
        fs::write(self.0.join(file), format!("name='{name}'\nentry='{entry}'\nmemory='{memory}'\nstorage='0B'\ncpu='0.25core'\nfilesystem='none'\n")).unwrap();
    }
}

#[test]
fn update_preserves_history_until_explicit_start_and_refusals_preserve_bytes() {
    let path = std::env::temp_dir().join(format!("toyboxes-update-test-{}", std::process::id()));
    fs::create_dir(&path).unwrap();
    let lab = Lab(path);
    fs::write(
        lab.0.join("a.wasm"),
        include_bytes!("../examples/hello.wasm"),
    )
    .unwrap();
    fs::write(
        lab.0.join("b.wasm"),
        wat::parse_str(
            r#"(module
        (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
        (memory (export "memory") 1 1)
        (data (i32.const 0) "Updated\0a")
        (func (export "_start") i32.const 0 i32.const 8 call $log drop))"#,
        )
        .unwrap(),
    )
    .unwrap();
    lab.manifest("old.toybox", "sample", "a.wasm", "8MiB");
    lab.manifest("new.toybox", "sample", "b.wasm", "12MiB");
    lab.manifest("big.toybox", "sample", "b.wasm", "24MiB");
    lab.manifest("other.toybox", "other", "a.wasm", "8MiB");
    lab.manifest("missing.toybox", "missing", "a.wasm", "8MiB");
    fs::write(lab.0.join("invalid.toybox"), "name = [").unwrap();
    lab.run(
        &[
            "init",
            "--memory",
            "16MiB",
            "--storage",
            "0B",
            "--cpu",
            "1core",
        ],
        0,
    );
    lab.run(&["create", "old.toybox"], 0);
    lab.run(&["create", "other.toybox"], 0);
    assert_eq!(
        lab.run(&["start", "sample"], 0)["data"][0]["logs"],
        "Hello, ToyBoxes!\n"
    );
    let before = lab.snapshot();
    for (name, file, code) in [
        ("sample", "invalid.toybox", "E_CONFIG"),
        ("sample", "other.toybox", "E_CONFIG"),
        ("missing", "missing.toybox", "E_NOT_FOUND"),
        ("sample", "big.toybox", "E_POOL"),
    ] {
        let result = lab.run(&["update", name, file], 1);
        assert_eq!(result["error"]["code"], code, "{result}");
        assert!(result.get("data").is_none());
        assert_eq!(lab.snapshot(), before);
    }

    let raw = || {
        serde_json::from_slice::<Value>(&fs::read(lab.0.join("pool/pool.json")).unwrap()).unwrap()
    };
    let old = raw();
    assert_eq!(
        lab.run(&["update", "sample", "new.toybox"], 0)["data"],
        json!({"action":"updated","name":"sample"})
    );
    let mut changed = raw();
    let index = changed["rows"]
        .as_array()
        .unwrap()
        .iter()
        .position(|row| row["spec"]["name"] == "sample")
        .unwrap();
    assert_ne!(changed["rows"][index]["spec"], old["rows"][index]["spec"]);
    changed["rows"][index]["spec"] = old["rows"][index]["spec"].clone();
    assert_eq!(changed, old, "only the selected specification can change");
    assert_eq!(
        lab.run(&["logs", "sample"], 0)["data"],
        "Hello, ToyBoxes!\n"
    );
    assert_eq!(
        lab.run(&["start", "sample"], 0)["data"][0]["logs"],
        "Updated\n"
    );
    assert_eq!(lab.run(&["stats"], 0)["data"]["running"], 0);
}
