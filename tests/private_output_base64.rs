//! Only owned, ordinary fixtures and pipe-based stdout.
#![cfg(all(
    target_pointer_width = "64",
    any(
        all(target_arch = "x86_64", target_os = "linux"),
        all(target_arch = "x86_64", target_os = "windows", target_env = "msvc"),
        all(target_arch = "aarch64", target_os = "macos"),
    )
))]

use std::collections::BTreeMap;
use std::ffi::OsStr;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::SystemTime;

struct Lab(PathBuf);
impl Lab {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-base64-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }

    fn put(&self, name: &str, bytes: impl AsRef<[u8]>) -> PathBuf {
        let path = self.0.join(name);
        fs::write(&path, bytes).unwrap();
        path
    }

    fn manifest(&self, entry: &str, runtime: &str, fs_policy: &str) -> PathBuf {
        self.put(
            "job.toybox",
            format!(
                "entry=\"{entry}\"\nruntime=\"{runtime}\"\nmemory=\"16MiB\"\nstorage=\"4KiB\"\ncpu=\"1core\"\nfilesystem=\"{fs_policy}\"\nnetwork=\"deny\"\nrestart=\"never\"\n"
            ),
        )
    }

    fn home(&self) -> PathBuf {
        self.0.join("unused pool")
    }

    fn cli(&self, args: &[&OsStr]) -> Output {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        cmd.current_dir(&self.0)
            .env_clear()
            .env("PATH", "")
            .env("TOYBOXES_HOME", self.home())
            .args(args)
            .stdin(Stdio::null());
        #[cfg(windows)]
        for key in ["SystemRoot", "WINDIR"] {
            if let Some(value) = std::env::var_os(key) {
                cmd.env(key, value);
            }
        }
        cmd.output().unwrap()
    }

    fn snapshot(&self) -> BTreeMap<PathBuf, (Vec<u8>, SystemTime)> {
        fs::read_dir(&self.0)
            .unwrap()
            .map(|item| {
                let path = item.unwrap().path();
                let meta = path.symlink_metadata().unwrap();
                assert!(meta.file_type().is_file());
                (
                    path.file_name().unwrap().into(),
                    (fs::read(path).unwrap(), meta.modified().unwrap()),
                )
            })
            .collect()
    }
}
impl Drop for Lab {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

use serde_json::{Value, json};

fn expect_output(out: Output, size: usize, encoded: &str) {
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    assert!(out.stderr.is_empty());
    let response: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(
        response,
        json!({"ok":true,"data":{
            "schema_version":1,"encoding":"base64","byte_length":size,"content":encoded
        }})
    );
}

fn refused(out: Output, code: &str) {
    let status = if code == "E_USAGE" { 2 } else { 1 };
    assert_eq!(out.status.code(), Some(status), "{out:?}");
    assert!(out.stderr.is_empty(), "{out:?}");
    let response: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(response["ok"], false);
    assert_eq!(response["error"]["code"], code);
    assert!(response.get("data").is_none());
}

fn export(lab: &Lab, manifest: &Path, flags: &[&str]) -> Output {
    let mut args = vec![
        OsStr::new("run"),
        manifest.as_os_str(),
        OsStr::new("--output-base64"),
        OsStr::new("--json"),
    ];
    args.extend(flags.iter().map(OsStr::new));
    lab.cli(&args)
}

fn writer(body: &str) -> Vec<u8> {
    wat::parse_str(format!(
        r#"(module
        (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
        (memory (export "memory") 2 2)
        (data (i32.const 0) "output")
        (data (i32.const 16) "\00\ff")
        (func (export "_start") {body}))"#
    ))
    .unwrap()
}

fn write_checked(pointer: usize, len: usize) -> String {
    format!(
        "(if (i32.ne (call $write (i32.const 0) (i32.const 6) (i32.const {pointer}) (i32.const {len})) (i32.const {len})) (then unreachable))"
    )
}

#[test]
fn canonical_binary_empty_and_full_cap() {
    let lab = Lab::new();
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    let large = "AAAA".repeat(65_536 / 3) + "AA==";
    assert_eq!(large.len(), 87_384);
    for (pointer, size, content) in [(16, 2, "AP8="), (32, 0, ""), (32, 65_536, large.as_str())] {
        lab.put("job.wasm", writer(&write_checked(pointer, size)));
        let before = lab.snapshot();
        expect_output(
            export(&lab, &manifest, &["--storage", "64KiB"]),
            size,
            content,
        );
        if size == 2 {
            let raw = lab.cli(&[
                OsStr::new("run"),
                manifest.as_os_str(),
                OsStr::new("--output-stdout"),
            ]);
            assert_eq!(raw.status.code(), Some(0));
            assert_eq!(raw.stdout, [0, 0xff]);
            assert!(raw.stderr.is_empty());
        }
        assert_eq!(lab.snapshot(), before);
        assert!(!lab.home().exists());
    }
}

#[test]
fn errors_never_return_encoded_bytes() {
    let lab = Lab::new();
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    for (body, flags, code) in [
        (String::new(), &[][..], "E_NOT_FOUND"),
        (write_checked(16, 2) + " unreachable", &[], "E_TRAP"),
        (
            write_checked(32, 65_536),
            &["--storage", "65535B"],
            "E_TRAP",
        ),
    ] {
        lab.put("job.wasm", writer(&body));
        let before = lab.snapshot();
        refused(export(&lab, &manifest, flags), code);
        assert_eq!(lab.snapshot(), before);
        assert!(!lab.home().exists());
    }
    let manifest = lab.manifest("job.wasm", "wasm", "none");
    refused(export(&lab, &manifest, &[]), "E_CONFIG");
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    let before = lab.snapshot();
    fs::create_dir(lab.home()).unwrap();
    refused(export(&lab, &manifest, &[]), "E_STATE");
    assert_eq!(fs::read_dir(lab.home()).unwrap().count(), 0);
    fs::remove_dir(lab.home()).unwrap();
    assert_eq!(lab.snapshot(), before);
}

#[test]
fn flag_conflicts_refuse_before_manifest_or_input() {
    let lab = Lab::new();
    for args in [
        vec![
            "run",
            "missing.toybox",
            "--output-base64",
            "--input-file",
            "missing.bin",
        ],
        vec![
            "run",
            "missing.toybox",
            "--output-base64",
            "--output-stdout",
            "--json",
        ],
        vec![
            "run",
            "missing.toybox",
            "--output-base64",
            "--output-base64",
            "--json",
        ],
        vec!["run", "missing.wasm", "--output-base64", "--json"],
    ] {
        let os: Vec<_> = args.iter().map(OsStr::new).collect();
        if args.contains(&"--json") && !args.contains(&"--output-stdout") {
            refused(lab.cli(&os), "E_USAGE");
        } else {
            let out = lab.cli(&os);
            assert_eq!(out.status.code(), Some(2), "{out:?}");
            assert!(out.stdout.is_empty());
            assert!(out.stderr.starts_with(b"E_USAGE: "));
        }
    }
    assert!(lab.snapshot().is_empty());
}

#[cfg(feature = "embedded-python")]
#[test]
fn source_python_example_uses_canonical_binary_envelope() {
    let lab = Lab::new();
    lab.put(
        "freezer-big-endian.py",
        include_bytes!("../examples/python/freezer-big-endian.py"),
    );
    let manifest = lab.put(
        "freezer-big-endian.toybox",
        include_bytes!("../examples/python/freezer-big-endian.toybox"),
    );
    let input = lab.put(
        "readings local.bin",
        [
            0x38, 0xff, 0x3d, 0xff, 0x51, 0xff, 0x60, 0xff, 0x4b, 0xff, 0x4a, 0xff,
        ],
    );
    let before = lab.snapshot();
    expect_output(
        export(&lab, &manifest, &["--input-file", input.to_str().unwrap()]),
        12,
        "/zj/Pf9R/2D/S/9K",
    );
    assert_eq!(lab.snapshot(), before);
}
