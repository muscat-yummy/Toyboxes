//! Public diagnostic entry point, isolated normal local states only.
use serde_json::{Value, json};
use std::ffi::{OsStr, OsString};
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::SystemTime;

const RECEIPT: &[u8] = include_bytes!("../examples/receipt.wasm");
const GUEST: &[u8] = include_bytes!("../runtimes/python/pocketpy.wasm");
const PRIVATE: &str = "only-this-ordinary-test-contains-my-receipt";
const PRIVATE_NAME: &str = "own-private-registration";

struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "toyboxes-doctor-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).expect("make a fresh owned test directory");
        let scratch = Self(path);
        fs::create_dir(scratch.0.join("empty-path")).unwrap();
        scratch
    }

    fn command(&self, args: &[&str], home: Option<&OsStr>, python: Option<&OsStr>) -> Output {
        let mut command = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        command
            .current_dir(&self.0)
            .env_clear()
            .env("HOME", &self.0)
            .env("PATH", self.0.join("empty-path"))
            .env("LC_ALL", "C")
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
        if let Some(value) = python {
            command.env("TOYBOXES_PYTHON", value);
        }
        command.output().unwrap()
    }

    fn doctor(&self, home: Option<&OsStr>, python: Option<&OsStr>) -> Value {
        let output = self.command(&["doctor", "--json"], home, python);
        assert_eq!(output.status.code(), Some(0), "{output:?}");
        assert!(output.stderr.is_empty(), "{output:?}");
        let stdout = std::str::from_utf8(&output.stdout).unwrap();
        assert_eq!(stdout.lines().count(), 1, "one JSON object per invocation");
        no_disclosure(stdout, &self.0);
        let response: Value = serde_json::from_str(stdout).unwrap();
        assert_eq!(response["ok"], true);
        assert_eq!(response.as_object().unwrap().len(), 2, "{response}");
        response["data"].clone()
    }

    fn setup(&self, args: &[&str], home: &Path) {
        let output = self.command(args, Some(home.as_os_str()), None);
        assert!(output.status.success(), "{output:?}");
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn no_disclosure(observed: &str, root: &Path) {
    let path = root.to_string_lossy();
    assert!(
        !observed.contains(path.as_ref()),
        "printed an operator path"
    );
    for forbidden in [
        PRIVATE,
        PRIVATE_NAME,
        "private-interpreter",
        "private-manifest",
    ] {
        assert!(
            !observed.contains(forbidden),
            "printed private name or value"
        );
    }
}

fn assert_data(data: Value, home_source: &str, status: &str, override_state: &str, selected: &str) {
    let expected = json!({
        "schema_version": 1,
        "version": env!("CARGO_PKG_VERSION"),
        "wasm": {"mode": "builtin"},
        "python": {
            "embedded": cfg!(feature = "embedded-python"),
            "override_state": override_state,
            "selected": selected,
        },
        "pool": {"home_source": home_source, "status": status},
    });
    assert_eq!(data, expected);
}

fn default_python() -> &'static str {
    if cfg!(feature = "embedded-python") {
        "embedded"
    } else {
        "unavailable"
    }
}

fn snapshot(dir: &Path) -> Vec<(OsString, Vec<u8>, SystemTime)> {
    let mut files: Vec<_> = fs::read_dir(dir)
        .unwrap()
        .map(|entry| {
            let entry = entry.unwrap();
            let meta = entry.metadata().unwrap();
            assert!(meta.is_file(), "expected only pool files");
            (
                entry.file_name(),
                fs::read(entry.path()).unwrap(),
                meta.modified().unwrap(),
            )
        })
        .collect();
    files.sort_unstable_by(|a, b| a.0.cmp(&b.0));
    files
}

#[test]
fn doctor_reports_unconfigured_and_unverified_inputs_without_creating_state() {
    let p = Scratch::new();
    assert_data(
        p.doctor(None, None),
        "default",
        "absent",
        "unset",
        default_python(),
    );
    assert!(!p.0.join(".toyboxes").exists());
    let missing = p.0.join("private-manifest-pool");
    assert_data(
        p.doctor(Some(missing.as_os_str()), Some(OsStr::new(""))),
        "override",
        "absent",
        "empty",
        "override_invalid",
    );
    assert!(!missing.exists());
    assert_data(
        p.doctor(
            Some(OsStr::new("")),
            Some(OsStr::new("private-interpreter.wasm")),
        ),
        "empty_override",
        "not_checked",
        "relative",
        "override_invalid",
    );

    let interpreter = p.0.join("private-interpreter.wasm");
    let expected = p.doctor(None, Some(interpreter.as_os_str()));
    assert_data(
        expected.clone(),
        "default",
        "absent",
        "absolute_unverified",
        "override_unverified",
    );
    fs::write(&interpreter, GUEST).unwrap();
    assert_eq!(p.doctor(None, Some(interpreter.as_os_str())), expected);
    assert_eq!(fs::read(interpreter).unwrap(), GUEST);
    assert!(!p.0.join(".toyboxes").exists());
}

#[test]
fn doctor_does_not_read_registered_values_or_modify_catalog_under_an_owners_lock() {
    let p = Scratch::new();
    let pool = p.0.join("pool");
    fs::write(p.0.join("receipt.wasm"), RECEIPT).unwrap();
    fs::write(
        p.0.join("private-manifest.toybox"),
        format!(
            "name='{PRIVATE_NAME}'\nentry='receipt.wasm'\nmemory='8MiB'\n\
             cpu='0.25core'\nstorage='4KiB'\nfilesystem='private'\n[env]\nBATCH='{PRIVATE}'\n"
        ),
    )
    .unwrap();
    p.setup(
        &[
            "init",
            "--memory",
            "16MiB",
            "--storage",
            "4KiB",
            "--cpu",
            "0.5core",
        ],
        &pool,
    );
    p.setup(&["create", "private-manifest.toybox"], &pool);
    p.setup(&["start", PRIVATE_NAME], &pool);
    let before = snapshot(&pool);
    assert!(
        before
            .iter()
            .any(|(_, bytes, _)| bytes == PRIVATE.as_bytes())
    );
    assert!(before.iter().any(|(_, bytes, _)| {
        std::str::from_utf8(bytes).is_ok_and(|text| text.contains(PRIVATE_NAME))
    }));

    let guard = File::options()
        .read(true)
        .write(true)
        .open(pool.join("pool.lock"))
        .unwrap();
    guard
        .try_lock()
        .expect("hold the normal owned catalog lock");
    assert_data(
        p.doctor(Some(pool.as_os_str()), None),
        "override",
        "present_unverified",
        "unset",
        default_python(),
    );
    let human = p.command(&["doctor"], Some(pool.as_os_str()), None);
    assert!(
        human.status.success() && human.stderr.is_empty(),
        "{human:?}"
    );
    let stdout = std::str::from_utf8(&human.stdout).unwrap();
    no_disclosure(stdout, &p.0);
    assert!(stdout.contains("ToyBoxes") && stdout.contains("Wasm") && stdout.contains("Python"));
    assert!(stdout.contains("catalog is present; its contents were not checked"));
    assert!(stdout.contains("No guest ran."));
    assert!(stdout.contains("does not check runtime files, catalog contents, or host limits"));
    drop(guard);
    assert_eq!(snapshot(&pool), before);
}

#[test]
fn doctor_distinguishes_unusable_metadata_from_content_it_never_reads() {
    let p = Scratch::new();
    let wrong_kind = p.0.join("private-manifest-wrong-kind");
    fs::write(&wrong_kind, PRIVATE).unwrap();
    assert_data(
        p.doctor(Some(wrong_kind.as_os_str()), None),
        "override",
        "unusable",
        "unset",
        default_python(),
    );
    let pool = p.0.join("pool");
    p.setup(&["init"], &pool);
    // A small nonempty regular catalog may be malformed; doctor never parses
    // it and deliberately says only present_unverified.
    fs::write(pool.join("pool.json"), "{ ordinary invalid catalog }").unwrap();
    let before = snapshot(&pool);
    assert_data(
        p.doctor(Some(pool.as_os_str()), None),
        "override",
        "present_unverified",
        "unset",
        default_python(),
    );
    assert_eq!(snapshot(&pool), before);

    let output = p.command(&["doctor", "private-manifest.toybox", "--json"], None, None);
    assert_eq!(output.status.code(), Some(2), "{output:?}");
    assert!(output.stderr.is_empty(), "{output:?}");
    no_disclosure(std::str::from_utf8(&output.stdout).unwrap(), &p.0);
    let rejected: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(rejected["ok"], false);
    assert_eq!(rejected["error"]["code"], "E_USAGE");
    assert!(rejected.get("data").is_none());
}
