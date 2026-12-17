use serde_json::{Value, json};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};
use toyboxes::{Limits, Managed, config};

struct Scratch(PathBuf);
impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "toyboxes-stats-details-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).unwrap();
        Self(path)
    }
}
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

struct OwnedChild(Child);
impl Drop for OwnedChild {
    fn drop(&mut self) {
        if matches!(self.0.try_wait(), Ok(None)) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
}

fn cli(home: &Path) -> Command {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
    cmd.env("TOYBOXES_HOME", home)
        .env_remove("TOYBOXES_PYTHON")
        .stdin(Stdio::null());
    cmd
}
fn invoke(home: &Path, args: &[&str]) -> Output {
    let result = cli(home).args(args).output().unwrap();
    assert!(result.stderr.is_empty());
    result
}
fn envelope(out: &Output, code: i32) -> Value {
    assert_eq!(out.status.code(), Some(code));
    serde_json::from_slice(&out.stdout).unwrap()
}

fn check_snapshot(home: &Path, running: usize, used: Limits, capacity: Limits) {
    let remaining = Limits {
        memory: capacity.memory - used.memory,
        storage: capacity.storage - used.storage,
        cpu: capacity.cpu - used.cpu,
    };
    let details = invoke(home, &["stats", "--details", "--json"]);
    assert_eq!(
        envelope(&details, 0),
        json!({"ok": true, "data": {
            "schema_version": 1,
            "capacity": capacity,
            "used": used,
            "remaining": remaining,
            "running": running,
            "active_slot_limit": 64,
            "remaining_active_slots": 64 - running
        }})
    );
    let text = invoke(home, &["stats", "--details"]);
    assert_eq!(text.status.code(), Some(0));
    assert_eq!(
        text.stdout,
        format!(
            "Active reservations: {running}/64 ({} active slots remaining)\nMemory: {}/{} B ({} B remaining)\nStorage: {}/{} B ({} B remaining)\nCPU: {}/{} millicores ({} millicores remaining)\n",
            64 - running, used.memory, capacity.memory, remaining.memory, used.storage, capacity.storage,
            remaining.storage, used.cpu, capacity.cpu, remaining.cpu
        ).into_bytes()
    );
}

#[test]
fn displays_partial_fit_full_cpu_and_refill_after_normal_stop() {
    let scratch = Scratch::new();
    let home = scratch.0.join("pool");
    let host = Managed::new(home.clone());
    let capacity = Limits {
        memory: 16 << 20,
        storage: 64 << 10,
        cpu: 1,
    };
    let zero = Limits {
        memory: 0,
        storage: 0,
        cpu: 0,
    };
    host.init(capacity).unwrap();
    check_snapshot(&home, 0, zero, capacity);

    let mut owned = config::load(Path::new("examples/hosting/west.toybox")).unwrap();
    owned.limits.storage = 32 << 10;
    owned.filesystem = true;
    let used = owned.limits;
    let mut competing = owned.clone();
    competing.name = "competing".into();
    host.create(owned).unwrap();
    host.create(competing).unwrap();
    let mut owner = OwnedChild(
        cli(&home)
            .args(["start", "west", "--json"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .unwrap(),
    );
    let deadline = Instant::now() + Duration::from_secs(10);
    while host.stats().unwrap().running != 1 {
        assert!(owner.0.try_wait().unwrap().is_none());
        assert!(Instant::now() < deadline, "owner did not admit");
        std::thread::sleep(Duration::from_millis(10));
    }
    check_snapshot(&home, 1, used, capacity);
    let refused = envelope(&invoke(&home, &["start", "competing", "--json"]), 1);
    assert_eq!(refused["error"]["code"], "E_POOL");
    assert!(refused.get("data").is_none());
    check_snapshot(&home, 1, used, capacity);

    let stopped = envelope(&invoke(&home, &["stop", "west", "--json"]), 0);
    assert_eq!(stopped["ok"], true);
    let deadline = Instant::now() + Duration::from_secs(10);
    while owner.0.try_wait().unwrap().is_none() {
        assert!(Instant::now() < deadline, "owner did not stop");
        std::thread::sleep(Duration::from_millis(10));
    }
    let rows = host.list().unwrap();
    assert_eq!(
        rows.iter().find(|row| row.name == "west").unwrap().state,
        "stopped"
    );
    assert_eq!(
        rows.iter()
            .find(|row| row.name == "competing")
            .unwrap()
            .state,
        "created"
    );
    check_snapshot(&home, 0, zero, capacity);
}

#[test]
fn legacy_bytes_and_details_flag_errors_keep_existing_contracts() {
    let scratch = Scratch::new();
    let absent = scratch.0.join("absent");
    let baseline_missing = invoke(&absent, &["stats", "--json"]);
    assert_eq!(baseline_missing.status.code(), Some(1));
    let new_missing = invoke(&absent, &["stats", "--details", "--json"]);
    assert_eq!(new_missing.status.code(), Some(1));
    assert_eq!(baseline_missing.stdout, new_missing.stdout);
    for flags in [
        &["stats", "--bogus", "--json"][..],
        &["stats", "--details", "--details", "--json"][..],
        &["--json", "stats", "--details", "--json"][..],
    ] {
        let invalid = envelope(&invoke(&absent, flags), 2);
        assert_eq!(invalid["error"]["code"], "E_USAGE");
        assert!(invalid.get("data").is_none());
    }
    assert!(!absent.exists());

    let home = scratch.0.join("pool");
    Managed::new(home.clone())
        .init(Limits {
            memory: 16 << 20,
            storage: 64 << 10,
            cpu: 1,
        })
        .unwrap();
    let legacy_text = invoke(&home, &["stats"]);
    assert_eq!(legacy_text.status.code(), Some(0));
    assert_eq!(
        legacy_text.stdout,
        b"Running: 0\nMemory: 0/16777216 B\nStorage: 0/65536 B\nCPU: 0/1 millicores\n"
    );
    let legacy_json = invoke(&home, &["stats", "--json"]);
    assert_eq!(legacy_json.status.code(), Some(0));
    assert_eq!(
        legacy_json.stdout,
        b"{\"ok\":true,\"data\":{\"capacity\":{\"memory\":16777216,\"storage\":65536,\"cpu\":1},\"used\":{\"memory\":0,\"storage\":0,\"cpu\":0},\"running\":0}}\n"
    );
    assert_eq!(
        invoke(&home, &["--json", "stats", "--details"]).stdout,
        invoke(&home, &["stats", "--details", "--json"]).stdout
    );
}
