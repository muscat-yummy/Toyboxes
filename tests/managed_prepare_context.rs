//! The public CLI identifies the first actual preparation failure without
//! turning a rejected batch into executed jobs. Only owned local fixtures.
use serde_json::{Value, json};
use std::fs;
use std::path::PathBuf;
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

const HELLO: &[u8] = include_bytes!("../examples/hello.wasm");
const GREETING: &str = "Hello, ToyBoxes!\n";
const FIRST: &str = "m-first-missing";
const SECOND: &str = "a-second-missing";
const GOOD: &str = "z-prepared-first";
const EXTRA: &str = "extra";
const PRIVATE: &str = "ordinary-private-manifest-value";

struct OwnedPool(PathBuf);

impl OwnedPool {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let project = Self(std::env::temp_dir().join(format!(
            "toyboxes-managed-prepare-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        )));
        fs::create_dir(&project.0).unwrap();
        fs::create_dir(project.0.join("empty-path")).unwrap();
        project.json(
            &[
                "init",
                "--memory",
                "24MiB",
                "--storage",
                "0B",
                "--cpu",
                "1core",
            ],
            0,
        );
        // The registration order, command order, and lexical order differ.
        for name in [SECOND, EXTRA, FIRST, GOOD] {
            let entry = Self::entry(name);
            let manifest = format!("{name}.toybox");
            fs::write(project.0.join(&entry), HELLO).unwrap();
            fs::write(
                project.0.join(&manifest),
                format!(
                    "entry='{entry}'\nmemory='8MiB'\nstorage='0B'\ncpu='0.25core'\n\
                     filesystem='none'\n[env]\nPRIVATE_SETTING='{PRIVATE}'\n"
                ),
            )
            .unwrap();
            assert_eq!(
                project.json(&["create", &manifest], 0)["data"]["name"],
                name
            );
        }
        project
    }

    fn entry(name: &str) -> String {
        format!("private-entry-{name}.wasm")
    }

    fn command(&self, args: &[&str], home: &str) -> Output {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        cmd.current_dir(&self.0)
            .env_clear()
            .env("HOME", &self.0)
            .env("PATH", self.0.join("empty-path"))
            .env("LC_ALL", "C")
            .env("TOYBOXES_HOME", self.0.join(home))
            .args(args);
        #[cfg(windows)]
        for key in ["SystemRoot", "WINDIR"] {
            if let Some(value) = std::env::var_os(key) {
                cmd.env(key, value);
            }
        }
        cmd.output().unwrap()
    }

    fn json(&self, args: &[&str], exit: i32) -> Value {
        self.json_at(args, "pool", exit)
    }

    fn json_at(&self, args: &[&str], home: &str, exit: i32) -> Value {
        let args = args.iter().copied().chain(["--json"]).collect::<Vec<_>>();
        let out = self.command(&args, home);
        assert_eq!(out.status.code(), Some(exit), "{out:?}");
        assert!(out.stderr.is_empty(), "{out:?}");
        let text = std::str::from_utf8(&out.stdout).unwrap();
        assert_eq!(text.lines().count(), 1);
        if exit != 0 {
            self.no_private_inputs(text);
        }
        let response: Value = serde_json::from_str(text).unwrap();
        assert_eq!(response.as_object().unwrap().len(), 2, "{response}");
        assert_eq!(response["ok"], exit == 0, "{response}");
        if exit != 0 {
            assert!(response.get("data").is_none(), "{response}");
            assert_eq!(
                response["error"].as_object().unwrap().len(),
                2,
                "{response}"
            );
        }
        response
    }

    fn no_private_inputs(&self, printed: &str) {
        assert!(
            !printed.contains(PRIVATE)
                && !printed.contains("PRIVATE_SETTING")
                && !printed.contains("private-entry-")
                && !printed.contains("transient_")
                && !printed.contains(self.0.to_string_lossy().as_ref()),
            "unexpected private details: {printed}"
        );
    }

    fn hide_entry(&self, name: &str) {
        let path = self.0.join(Self::entry(name));
        assert_eq!(fs::read(&path).unwrap(), HELLO);
        fs::remove_file(path).unwrap();
    }

    fn restore_entry(&self, name: &str) {
        let entry = self.0.join(Self::entry(name));
        assert!(!entry.exists());
        fs::write(entry, HELLO).unwrap();
    }

    fn refunded(&self) {
        assert_eq!(
            self.json(&["stats"], 0)["data"],
            json!({"capacity":{"memory":25_165_824,"storage":0,"cpu":1000},
                   "used":{"memory":0,"storage":0,"cpu":0}, "running":0}),
        );
    }

    fn status(&self, touched: &[&str], state: &str, error: &Value) {
        let list = self.json(&["list"], 0);
        let rows = list["data"].as_array().unwrap();
        assert_eq!(rows.len(), 4, "temporary rows must be gone");
        for row in rows {
            let name = row["name"].as_str().unwrap();
            assert!([FIRST, SECOND, GOOD, EXTRA].contains(&name));
            let touched = touched.contains(&name);
            let (want_state, want_error, want_fuel, want_logs) = match (touched, state) {
                (true, "succeeded") => ("succeeded", error, 70, GREETING),
                (true, _) => (state, error, 0, ""),
                _ => ("created", &Value::Null, 0, ""),
            };
            assert_eq!(row["state"], want_state, "{row}");
            assert_eq!(&row["error"], want_error, "{row}");
            assert_eq!(row["fuel_used"], want_fuel, "{row}");
            assert_eq!(self.json(&["logs", name], 0)["data"], want_logs);
        }
        self.refunded();
    }
}

impl Drop for OwnedPool {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn reports_first_actual_failed_registration_and_retries_identical_restored_entries() {
    let p = OwnedPool::new();
    p.hide_entry(FIRST);
    p.hide_entry(SECOND);
    let absent_entry = OwnedPool::entry(FIRST);
    let direct_args = ["run", &absent_entry, "--memory", "8MiB", "--storage", "0B"];
    let stateless = p.json_at(&direct_args, "unused-pool", 1);
    assert!(!p.0.join("unused-pool").exists());
    assert_eq!(
        p.json(&direct_args, 1),
        stateless,
        "managed run must stay unlabelled"
    );
    assert_eq!(stateless["error"]["code"], "E_IO");
    let raw = stateless["error"]["message"].as_str().unwrap();
    assert!(!raw.contains("batch not started"));
    p.status(&[], "created", &Value::Null);

    let batch = ["start", GOOD, FIRST, SECOND];
    let want_error = |failed: &str| {
        json!({"code":"E_IO", "message":format!(
            "batch not started: could not prepare sandbox '{failed}': {raw}"
        )})
    };
    let first = p.json(&batch, 1);
    assert_eq!(first["error"], want_error(FIRST));
    p.status(&[GOOD, FIRST, SECOND], "failed", &first["error"]);

    p.restore_entry(FIRST);
    let second = p.json(&batch, 1);
    assert_eq!(second["error"], want_error(SECOND));
    p.status(&[GOOD, FIRST, SECOND], "failed", &second["error"]);
    let restart = p.command(&["restart", SECOND], "pool");
    assert_eq!(restart.status.code(), Some(1));
    assert!(restart.stdout.is_empty());
    let stderr = std::str::from_utf8(&restart.stderr).unwrap();
    p.no_private_inputs(stderr);
    assert_eq!(
        stderr,
        format!("E_IO: {}\n", second["error"]["message"].as_str().unwrap())
    );
    p.status(&[GOOD, FIRST, SECOND], "failed", &second["error"]);

    p.restore_entry(SECOND);
    let retry = p.json(&batch, 0);
    let rows = retry["data"].as_array().unwrap();
    let mut names = Vec::new();
    for row in rows {
        names.push(row["name"].as_str().unwrap());
        assert_eq!(row["fuel_used"], 70);
        assert_eq!(row["logs"], GREETING);
        assert!(row["error"].is_null());
    }
    names.sort_unstable();
    assert_eq!(names, [SECOND, FIRST, GOOD]);
    p.status(&[GOOD, FIRST, SECOND], "succeeded", &Value::Null);
}

#[test]
fn capacity_and_duplicate_admission_errors_precede_any_preparation() {
    let p = OwnedPool::new();
    p.hide_entry(FIRST);
    for (args, code) in [
        (&["start", FIRST, GOOD, SECOND, EXTRA][..], "E_POOL"),
        (&["start", FIRST, FIRST][..], "E_BUSY"),
    ] {
        let refused = p.json(args, 1);
        assert_eq!(refused["error"]["code"], code);
        let msg = refused["error"]["message"].as_str().unwrap();
        assert!(!msg.contains("prepare sandbox"), "{refused}");
        assert!(!msg.contains(FIRST), "{refused}");
        p.status(&[], "created", &Value::Null);
    }
}
