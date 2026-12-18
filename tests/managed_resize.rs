//! Ordinary CLI resize in a private pool; no catalogue fixture mutation.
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
}

const INITIAL: &[&str] = &[
    "init",
    "--memory",
    "8MiB",
    "--storage",
    "32KiB",
    "--cpu",
    "0.125core",
];
const GROW: &[&str] = &[
    "resize",
    "--memory",
    "16MiB",
    "--storage",
    "64KiB",
    "--cpu",
    "0.25core",
];

#[test]
fn resize_existing_idle_pool_preserves_rows_history_and_enables_explicit_pair_start() {
    let path = std::env::temp_dir().join(format!("toyboxes-resize-test-{}", std::process::id()));
    fs::create_dir(&path).unwrap();
    let lab = Lab(path);
    assert_eq!(lab.run(GROW, 1)["error"]["code"], "E_NOT_FOUND");
    assert!(!lab.0.join("pool").exists());
    lab.run(INITIAL, 0);
    fs::write(
        lab.0.join("hello.wasm"),
        include_bytes!("../examples/hello.wasm"),
    )
    .unwrap();
    for name in ["west", "east"] {
        let manifest = format!("{name}.toybox");
        fs::write(
            lab.0.join(&manifest),
            include_str!("../examples/hello.toybox")
                .replace("name = \"hello\"", &format!("name = \"{name}\"")),
        )
        .unwrap();
        lab.run(&["create", &manifest], 0);
    }
    let greeting = "Hello, ToyBoxes!\n";
    let first = lab.run(&["start", "west"], 0);
    assert_eq!(
        first["data"][0],
        json!({"name":"west","fuel_used":70,"logs":greeting,"error":null})
    );
    let before = lab.snapshot();
    assert_eq!(
        lab.run(&["start", "west", "east"], 1)["error"]["code"],
        "E_POOL"
    );
    for args in [
        &["resize", "--memory", "16MiB", "--storage", "64KiB"][..],
        &[
            "resize",
            "--memory",
            "16MiB",
            "--storage",
            "64KiB",
            "--storage",
            "0B",
        ],
        &[
            "resize",
            "--memory",
            "16MiB",
            "--storage",
            "64KiB",
            "--cpu",
            "0.25core",
            "--fuel",
            "100000",
        ],
    ] {
        assert_eq!(lab.run(args, 2)["error"]["code"], "E_USAGE");
    }
    assert_eq!(lab.snapshot(), before);
    let expected_capacity = json!({"memory":16 << 20,"storage":64 << 10,"cpu":250});
    assert_eq!(lab.run(GROW, 0)["data"], expected_capacity);
    let mut expected = before;
    let bytes = &mut expected.iter_mut().find(|x| x.0 == "pool.json").unwrap().1;
    let mut json: Value = serde_json::from_slice(bytes).unwrap();
    json["capacity"] = expected_capacity;
    let mut actual = lab.snapshot();
    let new_bytes = &mut actual.iter_mut().find(|x| x.0 == "pool.json").unwrap().1;
    assert_eq!(serde_json::from_slice::<Value>(new_bytes).unwrap(), json);
    *new_bytes = bytes.clone();
    assert_eq!(actual, expected);
    assert_eq!(lab.run(&["logs", "west"], 0)["data"], greeting);
    let before_shrink = lab.snapshot();
    assert_eq!(
        lab.run(
            &[
                "resize",
                "--memory",
                "7MiB",
                "--storage",
                "64KiB",
                "--cpu",
                "0.25core"
            ],
            1
        )["error"]["code"],
        "E_POOL"
    );
    assert_eq!(lab.snapshot(), before_shrink);
    let pair = lab.run(&["start", "west", "east"], 0);
    let mut reports = pair["data"].as_array().unwrap().clone();
    reports.sort_by(|a, b| a["name"].as_str().unwrap().cmp(b["name"].as_str().unwrap()));
    assert_eq!(
        Value::Array(reports),
        json!([
            {"name":"east","fuel_used":70,"logs":greeting,"error":null},
            {"name":"west","fuel_used":70,"logs":greeting,"error":null}
        ])
    );
    let stats = lab.run(&["stats"], 0);
    assert_eq!(stats["data"]["running"], 0);
    assert_eq!(
        stats["data"]["used"],
        json!({"memory":0,"storage":0,"cpu":0})
    );
}
