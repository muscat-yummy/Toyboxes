//! Manifest metadata diagnostics: normal owned files and public CLI output only.
use serde_json::{Value, json};
use std::ffi::{OsStr, OsString};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::SystemTime;

const ENTRY: &str = "private-entry-sentinel.wasm";
const LEGACY: &str = "Configuration valid; guest not loaded";
const OPAQUE: &[u8] = b"not a module; just ordinary opaque test data";
const LEAK_MARKERS: [&str; 8] = [
    "private-entry-sentinel",
    "private-python-sentinel",
    "private-manifest-default",
    "private-sandbox-name",
    "PRIVATE_FLAG",
    "only-this-manifest-contains-me",
    "private-runtime-override",
    "private-pool-override",
];

struct Project(PathBuf);

impl Project {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let p = Self(std::env::temp_dir().join(format!(
            "toyboxes-manifest-details-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        )));
        fs::create_dir(&p.0).unwrap();
        fs::create_dir(p.0.join("empty-path")).unwrap();
        fs::write(p.0.join(ENTRY), OPAQUE).unwrap();
        p
    }

    fn write(&self, file: &str, contents: &str) {
        fs::write(self.0.join(file), contents).unwrap();
    }

    fn command(&self, args: &[&str], home: Option<&OsStr>) -> Output {
        let mut command = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        command
            .current_dir(&self.0)
            .env_clear()
            .env("HOME", &self.0)
            .env("PATH", self.0.join("empty-path"))
            .env("LC_ALL", "C")
            .env(
                "TOYBOXES_PYTHON",
                self.0.join("private-runtime-override.wasm"),
            )
            .args(args);
        #[cfg(windows)]
        for key in ["SystemRoot", "WINDIR"] {
            if let Some(value) = std::env::var_os(key) {
                command.env(key, value);
            }
        }
        if let Some(value) = home {
            command.env("TOYBOXES_HOME", value);
        }
        let output = command.output().unwrap();
        for raw in [&output.stdout, &output.stderr] {
            let observed = std::str::from_utf8(raw).unwrap();
            assert!(!observed.contains(self.0.to_string_lossy().as_ref()));
            assert!(LEAK_MARKERS.iter().all(|marker| !observed.contains(marker)));
        }
        output
    }

    fn json(&self, args: &[&str], home: Option<&OsStr>, exit: i32) -> Value {
        let output = self.command(args, home);
        assert_eq!(output.status.code(), Some(exit), "{output:?}");
        assert!(output.stderr.is_empty(), "{output:?}");
        let text = std::str::from_utf8(&output.stdout).unwrap();
        assert_eq!(text.lines().count(), 1);
        let value: Value = serde_json::from_str(text).unwrap();
        assert_eq!(value["ok"], exit == 0);
        assert_eq!(value.as_object().unwrap().len(), 2);
        value
    }
}

impl Drop for Project {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn snapshot(path: &Path) -> Vec<(OsString, SystemTime, Option<Vec<u8>>)> {
    let mut entries: Vec<_> = fs::read_dir(path)
        .unwrap()
        .map(|ent| {
            let ent = ent.unwrap();
            let meta = ent.metadata().unwrap();
            let bytes = meta.is_file().then(|| fs::read(ent.path()).unwrap());
            (ent.file_name(), meta.modified().unwrap(), bytes)
        })
        .collect();
    entries.sort_unstable_by(|a, b| a.0.cmp(&b.0));
    entries
}

#[test]
fn details_exposes_only_normalized_defaults_and_preserves_legacy_success() {
    let p = Project::new();
    let file = "private-manifest-default.toybox";
    p.write(file, &format!("entry='{ENTRY}'\n"));
    let before = snapshot(&p.0);
    let empty = Some(OsStr::new(""));
    assert_eq!(
        p.json(&["check-config", file, "--json"], empty, 0),
        json!({"ok": true, "data": LEGACY}),
    );
    let legacy = p.command(&["check-config", file], empty);
    assert!(legacy.status.success() && legacy.stderr.is_empty());
    assert_eq!(legacy.stdout, format!("{LEGACY}\n").as_bytes());
    assert_eq!(
        p.json(&["check-config", "--json", file, "--details"], empty, 0),
        json!({"ok": true, "data": {
            "schema_version": 1,
            "scope": "manifest_and_entry_metadata",
            "runtime_verified": false,
            "runtime": "wasm",
            "limits": {"memory": 67_108_864, "storage": 1_048_576, "cpu": 250},
            "fuel": 100_000_000,
            "filesystem": "private", "network": "deny", "restart": "never",
            "env_key_count": 0,
        }}),
    );
    assert_eq!(snapshot(&p.0), before);
}

#[test]
fn details_counts_keys_and_reports_explicit_python_settings_without_loading_any_runtime() {
    let p = Project::new();
    let file = "details.toybox";
    p.write(
        "private-python-sentinel.py",
        "this should never be parsed: !",
    );
    p.write(
        file,
        "entry='private-python-sentinel.py'\nname='private-sandbox-name'\n\
         runtime='python'\nmemory='24MiB'\nstorage='0B'\ncpu='0.001core'\nfuel=73\n\
         filesystem='none'\nnetwork='deny'\nrestart='never'\n\
         [env]\nPRIVATE_FLAG='only-this-manifest-contains-me'\nSECOND_FLAG='2'\n",
    );
    p.write("private-pool-override", "an existing file, not a pool");
    let pool = p.0.join("private-pool-override");
    let home = Some(pool.as_os_str());
    let before = snapshot(&p.0);
    assert_eq!(
        p.json(&["check-config", file, "--details", "--json"], home, 0),
        json!({"ok": true, "data": {
            "schema_version": 1,
            "scope": "manifest_and_entry_metadata",
            "runtime_verified": false,
            "runtime": "python",
            "limits": {"memory": 25_165_824, "storage": 0, "cpu": 1},
            "fuel": 73,
            "filesystem": "none", "network": "deny", "restart": "never",
            "env_key_count": 2,
        }}),
    );
    let human = p.command(&["check-config", file, "--details"], home);
    assert!(human.status.success() && human.stderr.is_empty());
    let stdout = std::str::from_utf8(&human.stdout).unwrap();
    assert_eq!(stdout.lines().next(), Some(LEGACY));
    for line in [
        "Runtime: python",
        "Fuel: 73",
        "Filesystem: none",
        "Network: deny",
        "Restart: never",
        "Environment keys: 2",
        "Scope: manifest and entry metadata only; runtime not verified.",
    ] {
        assert!(stdout.lines().any(|observed| observed == line), "{stdout}");
    }
    assert!(
        stdout
            .lines()
            .any(|line| line.starts_with("Logical limits:"))
    );
    assert_eq!(snapshot(&p.0), before);
}

#[test]
fn details_preserves_manifest_and_usage_failures_without_partial_data() {
    let p = Project::new();
    let file = "invalid.toybox";
    for (manifest, code) in [
        (format!("entry='{ENTRY}'\nnetwork='allow'\n"), "E_CONFIG"),
        (format!("entry='{ENTRY}'\nmemory='1B'\n"), "E_CONFIG"),
        (format!("entry='{ENTRY}'\nfuel=0\n"), "E_CONFIG"),
        (format!("entry='{ENTRY}'\nruntime='python'\n"), "E_CONFIG"),
        (
            format!("entry='{ENTRY}'\nunknown='only-this-manifest-contains-me'\n"),
            "E_CONFIG",
        ),
        ("entry='absent.wasm'\n".into(), "E_IO"),
    ] {
        p.write(file, &manifest);
        let before = snapshot(&p.0);
        let plain = p.json(&["check-config", file, "--json"], None, 1);
        let details = p.json(&["check-config", file, "--details", "--json"], None, 1);
        assert_eq!(details, plain);
        assert_eq!(details["error"]["code"], code);
        assert!(details.get("data").is_none());
        assert_eq!(snapshot(&p.0), before);
    }
    p.write(file, &format!("entry='{ENTRY}'\n"));
    let before = snapshot(&p.0);
    for args in [
        &["check-config", file, "--unknown", "--json"][..],
        &["check-config", "--details", file, "--json"],
        &["check-config", file, "--details", "--details", "--json"],
        &["check-config", file, "--details", "--json", "--json"],
    ] {
        let error = p.json(args, None, 2);
        assert_eq!(error["error"]["code"], "E_USAGE");
        assert!(error.get("data").is_none());
    }
    assert_eq!(snapshot(&p.0), before);
}
