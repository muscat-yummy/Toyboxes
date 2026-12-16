//! Drive the installed interface (not an imitation parser) in a private home per test.
use serde_json::Value;
use std::fs;
use std::path::PathBuf;
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

const HELLO: &[u8] = include_bytes!("../examples/hello.wasm");
const GREETING: &str = "Hello, ToyBoxes!\n";

struct Project(PathBuf);

impl Project {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "toyboxes-cli-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).unwrap();
        let project = Self(path);
        fs::create_dir(project.0.join("app")).unwrap();
        fs::write(project.0.join("app/hello.wasm"), HELLO).unwrap();
        fs::write(
            project.0.join("app/hello.toybox"),
            include_str!("../examples/hello.toybox"),
        )
        .unwrap();
        project
    }

    fn command(&self, args: &[&str]) -> Command {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        cmd.current_dir(&self.0)
            .env("TOYBOXES_HOME", self.0.join("pool"))
            .args(args);
        cmd
    }

    fn json(&self, args: &[&str], success: bool) -> Value {
        let output = self.command(args).arg("--json").output().unwrap();
        envelope(output, success)
    }
}

impl Drop for Project {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn envelope(output: Output, success: bool) -> Value {
    assert!(output.stderr.is_empty(), "{output:?}");
    let json: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(output.status.success(), success, "{json}");
    assert_eq!(json["ok"], success, "{json}");
    if !success {
        assert!(json["error"]["code"].is_string(), "{json}");
        assert!(json["error"]["message"].is_string(), "{json}");
    }
    json
}

#[test]
fn published_guest_matches_source_and_runs_without_init() {
    assert_eq!(
        wat::parse_str(include_str!("../examples/hello.wat")).unwrap(),
        HELLO
    );
    let p = Project::new();
    let stdout = p
        .command(&["run", "app/hello.wasm", "--memory", "64MiB"])
        .output()
        .unwrap();
    assert!(stdout.status.success(), "{stdout:?}");
    assert_eq!(stdout.stdout, GREETING.as_bytes());
    let output = p.json(&["run", "app/hello.toybox"], true);
    assert_eq!(output["data"][0]["logs"], GREETING);
    assert_eq!(output["data"][0]["name"], "hello");
    assert!(!p.0.join("pool").exists());
}

#[test]
fn pool_refusal_reports_the_configured_logical_limit_without_changing_json() {
    for (dimension, pool, request, ceiling) in [
        (
            "memory",
            ("7MiB", "0B", "0.5core"),
            ("8MiB", "0B", "0.001core", "none"),
            "7340032 bytes",
        ),
        (
            "storage",
            ("16MiB", "0B", "0.5core"),
            ("8MiB", "32KiB", "0.001core", "private"),
            "0 bytes",
        ),
        (
            "cpu",
            ("16MiB", "0B", "0.001core"),
            ("8MiB", "0B", "0.002core", "none"),
            "1 millicore",
        ),
    ] {
        let p = Project::new();
        let (pool_memory, pool_storage, pool_cpu) = pool;
        p.json(
            &[
                "init",
                "--memory",
                pool_memory,
                "--storage",
                pool_storage,
                "--cpu",
                pool_cpu,
            ],
            true,
        );
        let (memory, storage, cpu, filesystem) = request;
        fs::write(
            p.0.join("app/pressure.toybox"),
            format!(
                "entry = 'hello.wasm'\nmemory = '{memory}'\nstorage = '{storage}'\n\
                 cpu = '{cpu}'\nfilesystem = '{filesystem}'\n"
            ),
        )
        .unwrap();
        let reply = p.json(&["create", "app/pressure.toybox"], false);
        assert_eq!(reply.as_object().unwrap().len(), 2, "{reply}");
        assert_eq!(reply["error"].as_object().unwrap().len(), 2, "{reply}");
        assert_eq!(reply["error"]["code"], "E_POOL");
        let message = reply["error"]["message"].as_str().unwrap();
        assert!(message.to_ascii_lowercase().contains(dimension), "{reply}");
        assert!(message.contains(ceiling), "{reply}");
        assert_eq!(p.json(&["list"], true)["data"], serde_json::json!([]));
        assert_eq!(
            p.json(&["stats"], true)["data"]["used"],
            serde_json::json!({"cpu":0,"memory":0,"storage":0})
        );
    }
}

#[test]
fn managed_lifecycle_persists_between_invocations() {
    let p = Project::new();
    let init = p.json(&["init", "--memory", "256MiB", "--cpu", "0.5core"], true);
    assert_eq!(init["data"]["cpu"], 500);
    p.json(&["create", "app/hello.toybox"], true);
    fs::write(p.0.join("app/job.toybox"), "entry = 'hello.wasm'\n").unwrap();
    let create = p.json(&["create", "app/job.toybox"], true);
    assert_eq!(create["data"]["name"], "job");
    let started = p.json(&["start", "hello", "job"], true);
    let reports = started["data"].as_array().unwrap();
    assert_eq!(reports.len(), 2);
    assert!(reports.iter().all(|r| r["logs"] == GREETING));
    assert_eq!(p.json(&["logs", "hello"], true)["data"], GREETING);
    let list = p.json(&["list"], true);
    assert!(
        list["data"]
            .as_array()
            .unwrap()
            .iter()
            .all(|row| row["state"] == "succeeded")
    );
    assert_eq!(
        p.json(&["restart", "job"], true)["data"][0]["logs"],
        GREETING
    );
    let stats = p.json(&["stats"], true);
    assert_eq!(stats["data"]["running"], 0);
    assert_eq!(stats["data"]["used"]["memory"], 0);
    p.json(&["remove", "hello"], true);
    p.json(&["remove", "job"], true);
    assert_eq!(p.json(&["list"], true)["data"], serde_json::json!([]));
}

#[test]
fn reject_invalid_policy_and_unknown_args_without_echoing_manifest_values() {
    let p = Project::new();
    for extra in [
        "network='allow'",
        "restart='always'",
        "filesystem='host'",
        "runtime='python'",
        "env={SECRET=12}",
        "network='deny'\nnetwork='deny'",
        "typo='sensitive-value'",
        "env={SECRET='sensitive-value',BROKEN=true}",
        "cpu='0.0001core'",
        "memory='64MB'",
    ] {
        fs::write(
            p.0.join("app/test.toybox"),
            format!("entry='hello.wasm'\n{extra}"),
        )
        .unwrap();
        let result = p.json(&["run", "app/test.toybox"], false);
        assert_eq!(result["error"]["code"], "E_CONFIG", "{extra}");
        assert!(!result.to_string().contains("sensitive-value"));
    }
    for args in [
        &["start"][..],
        &["list", "surplus"],
        &["init", "--cpu", "1core", "--cpu", "1core"],
        &["run", "app/hello.wasm", "--unknown", "x"],
        &["list", "--json"],
    ] {
        assert_eq!(p.json(args, false)["error"]["code"], "E_USAGE");
    }
}

#[test]
fn guest_failure_preserves_structured_report_and_terminal_safety() {
    let p = Project::new();
    let bytes = wat::parse_str(
        r#"(module
        (import "toyboxes" "log" (func (param i32 i32) (result i32)))
        (memory (export "memory") 1)
        (data (i32.const 0) "\1b[31mtest\0a")
        (func (export "_start")
          (drop (call 0 (i32.const 0) (i32.const 10)))
          unreachable))"#,
    )
    .unwrap();
    fs::write(p.0.join("trap.wasm"), bytes).unwrap();
    let response = p.json(&["run", "trap.wasm"], false);
    assert_eq!(response["data"][0]["error"], response["error"]);
    assert!(
        response["data"][0]["logs"]
            .as_str()
            .unwrap()
            .contains("test")
    );
    let text = p.command(&["run", "trap.wasm"]).output().unwrap();
    assert!(!text.status.success());
    assert!(!text.stdout.contains(&27));
    assert!(String::from_utf8(text.stdout).unwrap().contains("test"));
}

#[test]
fn stop_from_another_terminal_releases_the_reservation() {
    use std::process::Stdio;
    use std::time::{Duration, Instant};
    let p = Project::new();
    p.json(&["init"], true);
    let guest = wat::parse_str(
        r#"(module (memory (export "memory") 1 1)
              (func (export "_start") (loop br 0)))"#,
    )
    .unwrap();
    fs::write(p.0.join("work.wasm"), guest).unwrap();
    fs::write(
        p.0.join("work.toybox"),
        "entry = 'work.wasm'\ncpu = '0.01core'\n",
    )
    .unwrap();
    p.json(&["create", "work.toybox"], true);
    let mut worker = p
        .command(&["start", "work", "--json"])
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let deadline = Instant::now() + Duration::from_secs(10);
    let mut stop_sent = false;
    while worker.try_wait().unwrap().is_none() {
        if Instant::now() > deadline {
            let _ = worker.kill();
            let _ = worker.wait();
            panic!("foreground start did not react to stop");
        }
        if !stop_sent && p.json(&["stats"], true)["data"]["running"] == 1 {
            p.json(&["stop", "work"], true);
            stop_sent = true;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    let response = envelope(worker.wait_with_output().unwrap(), false);
    assert_eq!(response["error"]["code"], "E_STOPPED", "{response}");
    assert!(stop_sent);
    assert_eq!(p.json(&["stats"], true)["data"]["running"], 0);
    assert_eq!(p.json(&["list"], true)["data"][0]["state"], "stopped");
}

#[test]
fn manifest_entries_must_stay_under_the_config_directory() {
    let p = Project::new();
    fs::write(p.0.join("outside.wasm"), HELLO).unwrap();
    for entry in [
        "../outside.wasm",
        "/outside.wasm",
        "C:/outside.wasm",
        r"..\outside.wasm",
    ] {
        fs::write(p.0.join("app/test.toybox"), format!("entry='{entry}'")).unwrap();
        assert_eq!(
            p.json(&["run", "app/test.toybox"], false)["error"]["code"],
            "E_CONFIG"
        );
    }
    #[cfg(unix)]
    {
        std::os::unix::fs::symlink("..", p.0.join("app/out")).unwrap();
        fs::write(p.0.join("app/test.toybox"), "entry='out/outside.wasm'").unwrap();
        assert_eq!(
            p.json(&["run", "app/test.toybox"], false)["error"]["code"],
            "E_CONFIG"
        );
    }
}

#[test]
fn host_imports_receive_only_manifest_values_and_use_private_storage() {
    let p = Project::new();
    let bytes = wat::parse_str(include_str!("../examples/receipt.wat")).unwrap();
    assert_eq!(bytes, include_bytes!("../examples/receipt.wasm"));
    let manifest = include_str!("../examples/receipt.toybox");
    fs::write(p.0.join("app/receipt.wasm"), bytes).unwrap();
    fs::write(p.0.join("app/receipt.toybox"), manifest).unwrap();
    let out = p
        .command(&["run", "app/receipt.toybox", "--json"])
        .env("BATCH", "host-only")
        .output()
        .unwrap();
    assert_eq!(envelope(out, true)["data"][0]["logs"], "batch-042");
    assert!(!p.0.join("batch.txt").exists());
    assert!(!p.0.join("app/batch.txt").exists());
    fs::write(
        p.0.join("app/receipt.toybox"),
        manifest.replace("private", "none"),
    )
    .unwrap();
    p.json(&["run", "app/receipt.toybox"], false);
}

#[test]
fn check_config_validates_settings_without_loading_guest_or_opening_state() {
    let p = Project::new();
    fs::write(p.0.join("app/hello.wasm"), b"not a module").unwrap();
    let file = p.0.join("app/hello.toybox");
    fs::write(&file, "entry='hello.wasm'\nenv={VALUE='hidden'}").unwrap();
    let check = p.json(&["check-config", "app/hello.toybox"], true);
    assert!(!check.to_string().contains("hidden"));
    assert!(!check.to_string().contains("hello"));
    assert!(!p.0.join("pool").exists());
    fs::write(&file, "entry='hello.wasm'\nnetwork='allow'").unwrap();
    let error = p.json(&["check-config", "app/hello.toybox"], false);
    assert_eq!(error["error"]["code"], "E_CONFIG");
    assert!(!p.0.join("pool").exists());
}
