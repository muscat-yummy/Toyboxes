//! Ordinary batch CLI create in a private pool; no catalogue fixture mutation.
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
fn batch_create_is_atomic_and_respects_catalog_bound() {
    let path =
        std::env::temp_dir().join(format!("toyboxes-batch-create-test-{}", std::process::id()));
    fs::create_dir(&path).unwrap();
    let lab = Lab(path);
    fs::write(
        lab.0.join("hello.wasm"),
        include_bytes!("../examples/hello.wasm"),
    )
    .unwrap();
    for (file, name, memory) in [
        ("old.toybox", "old", "8MiB"),
        ("west.toybox", "west", "8MiB"),
        ("east.toybox", "east", "8MiB"),
        ("big.toybox", "big", "24MiB"),
    ] {
        lab.manifest(file, name, "hello.wasm", memory);
    }
    fs::write(lab.0.join("bad.toybox"), "entry = [").unwrap();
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
    assert_eq!(
        lab.run(&["create", "old.toybox"], 0)["data"],
        json!({"action":"created","name":"old"})
    );
    assert_eq!(lab.run(&["start", "old"], 0)["data"][0]["fuel_used"], 70);
    let snapshot = lab.snapshot();
    for (second, code, ordinal) in [
        ("bad.toybox", "E_CONFIG", "could not load manifest 2 of 2"),
        ("old.toybox", "E_EXISTS", "batch member 2:"),
        ("west.toybox", "E_EXISTS", "batch member 2:"),
        ("big.toybox", "E_POOL", "batch member 2:"),
    ] {
        let error = lab.run(&["create", "west.toybox", second], 1);
        assert_eq!(error["error"]["code"], code);
        let message = error["error"]["message"].as_str().unwrap();
        assert!(message.starts_with(ordinal), "{message}");
        assert!(!message.contains(".toybox") && !message.contains("toyboxes-batch-create-test"));
        assert!(error.get("data").is_none());
        assert_eq!(lab.snapshot(), snapshot);
    }
    let missing = ["create"]
        .into_iter()
        .chain(std::iter::repeat_n("missing.toybox", 65))
        .collect::<Vec<_>>();
    assert_eq!(lab.run(&missing, 1)["error"]["code"], "E_SIZE");
    assert_eq!(lab.snapshot(), snapshot);

    assert_eq!(
        lab.run(&["create", "west.toybox", "east.toybox"], 0)["data"],
        json!({"created":["west","east"]})
    );
    let pair = lab.run(&["start", "west", "east"], 0);
    let mut reports = pair["data"].as_array().unwrap().clone();
    reports.sort_by(|a, b| a["name"].as_str().cmp(&b["name"].as_str()));
    assert_eq!(
        reports,
        vec![
            json!({"name":"east","fuel_used":70,"logs":"Hello, ToyBoxes!\n","error":null}),
            json!({"name":"west","fuel_used":70,"logs":"Hello, ToyBoxes!\n","error":null})
        ]
    );
    let names: Vec<_> = (0..62).map(|i| format!("job-{i:02}")).collect();
    let paths: Vec<_> = names
        .iter()
        .map(|name| {
            let path = format!("{name}.toybox");
            lab.manifest(&path, name, "hello.wasm", "8MiB");
            path
        })
        .collect();
    let mut fill = vec!["create"];
    fill.extend(paths[..60].iter().map(String::as_str));
    assert_eq!(lab.run(&fill, 0)["data"]["created"], json!(names[..60]));
    let before = lab.snapshot();
    let error = lab.run(&["create", &paths[60], &paths[61]], 1);
    assert_eq!(error["error"]["code"], "E_SIZE");
    assert!(
        error["error"]["message"]
            .as_str()
            .unwrap()
            .starts_with("batch member 2:")
    );
    assert_eq!(lab.snapshot(), before);
    lab.run(&["create", &paths[60]], 0);
    assert_eq!(lab.run(&["list"], 0)["data"].as_array().unwrap().len(), 64);
    assert_eq!(lab.run(&["logs", "old"], 0)["data"], "Hello, ToyBoxes!\n");
}
