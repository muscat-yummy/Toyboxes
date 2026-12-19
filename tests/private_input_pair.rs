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
            "toyboxes-pair-{}-{}",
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

    fn pair(&self, manifest: &Path, first: &Path, second: &Path, flags: &[&str]) -> Output {
        let mut args = vec![
            OsStr::new("run"),
            manifest.as_os_str(),
            OsStr::new("--input-file"),
            first.as_os_str(),
            OsStr::new("--aux-input-file"),
            second.as_os_str(),
        ];
        args.extend(flags.iter().map(OsStr::new));
        self.cli(&args)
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

fn exported(out: Output, expected: &[u8]) {
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    assert_eq!(out.stdout, expected, "{out:?}");
    assert!(out.stderr.is_empty(), "{out:?}");
}

fn refused(out: Output, status: i32, code: &str) {
    assert_eq!(out.status.code(), Some(status), "{out:?}");
    assert!(out.stdout.is_empty(), "{out:?}");
    let text = std::str::from_utf8(&out.stderr).unwrap();
    assert!(text.starts_with(&format!("{code}: ")), "{out:?}");
    assert!(!text.contains("ordinary guest log marker"));
    assert!(!text.contains("toyboxes-pair-"));
}

const COPY_PAIR: &str = r#"(module
    (import "toyboxes" "read" (func $read (param i32 i32 i32 i32) (result i32)))
    (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
    (memory (export "memory") 2 2)
    (data (i32.const 0) "inputinput2output")
    (func (export "_start") (local $n i32)
        (if (i32.ne (call $read (i32.const 0) (i32.const 5) (i32.const 32) (i32.const 65536)) FIRST)
          (then unreachable))
        (local.set $n (call $read (i32.const 5) (i32.const 6) (i32.const 34) (i32.const 2)))
        (if (i32.ne (local.get $n) SECOND) (then unreachable))
        (if (i32.ne
              (call $write (i32.const 11) (i32.const 6) (i32.const 32) (i32.add (i32.const 2) (local.get $n)))
              (i32.add (i32.const 2) (local.get $n))) (then unreachable))))"#;

#[test]
fn ordered_binary_pair_and_shared_transfer_cap() {
    let lab = Lab::new();
    let mut first_data = vec![b'a'; 65_534];
    first_data[..2].copy_from_slice(&[0, 0xff]);
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    let first = lab.put("first local.bin", first_data);
    let second = lab.put("second local.bin", [0x81, b'B']);
    lab.put(
        "job.wasm",
        wat::parse_str(
            COPY_PAIR
                .replace("FIRST", "(i32.const 65534)")
                .replace("SECOND", "(i32.const 2)"),
        )
        .unwrap(),
    );
    let flags = ["--storage", "128KiB", "--output-stdout"];
    let before = lab.snapshot();
    exported(
        lab.pair(&manifest, &first, &second, &flags),
        &[0, 0xff, 0x81, b'B'],
    );
    assert_eq!(lab.snapshot(), before);
    let too_big = lab.put("other local.bin", b"new");
    let before = lab.snapshot();
    refused(lab.pair(&manifest, &first, &too_big, &flags), 1, "E_SIZE");
    refused(
        lab.pair(&manifest, &first, &lab.0.join("missing local.bin"), &flags),
        1,
        "E_IO",
    );
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());
}

#[test]
fn empty_aux_is_present_at_zero_remaining_storage() {
    let lab = Lab::new();
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    // The read must return zero (not missing). Use JSON so the body need not
    // allocate an output file beyond the already-full private store.
    let wat = COPY_PAIR
        .split("        (if (i32.ne\n")
        .next()
        .unwrap()
        .to_owned()
        + "))";
    lab.put(
        "job.wasm",
        wat::parse_str(
            wat.replace("FIRST", "(i32.const 2)")
                .replace("SECOND", "(i32.const 0)"),
        )
        .unwrap(),
    );
    let first = lab.put("first.bin", [0, 0xff]);
    let second = lab.put("second.bin", []);
    let before = lab.snapshot();
    let out = lab.pair(&manifest, &first, &second, &["--storage", "2B", "--json"]);
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    assert!(out.stderr.is_empty());
    let result: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(result["ok"], true);
    assert!(result["data"][0]["error"].is_null());
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());
}

#[test]
fn invalid_pair_combinations_refuse_before_source() {
    let lab = Lab::new();
    for args in [
        vec!["run", "missing.toybox", "--aux-input-file", "second.bin"],
        vec![
            "run",
            "missing.wasm",
            "--input-file",
            "first.bin",
            "--aux-input-file",
            "second.bin",
        ],
        vec![
            "run",
            "missing.toybox",
            "--input-stdin",
            "--aux-input-file",
            "second.bin",
        ],
        vec![
            "run",
            "missing.toybox",
            "--input-file",
            "first.bin",
            "--aux-input-file",
            "second.bin",
            "--aux-input-file",
            "third.bin",
        ],
    ] {
        let args: Vec<_> = args.iter().map(OsStr::new).collect();
        refused(lab.cli(&args), 2, "E_USAGE");
    }
    let first = lab.0.join("first.bin");
    let second = lab.0.join("second.bin");
    lab.put(
        "job.wasm",
        wat::parse_str("(module (func (export \"_start\") unreachable))").unwrap(),
    );
    let manifest = lab.manifest("job.wasm", "wasm", "none");
    refused(lab.pair(&manifest, &first, &second, &[]), 1, "E_CONFIG");
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    let before = lab.snapshot();
    fs::create_dir(lab.home()).unwrap();
    refused(lab.pair(&manifest, &first, &second, &[]), 1, "E_STATE");
    assert_eq!(fs::read_dir(lab.home()).unwrap().count(), 0);
    fs::remove_dir(lab.home()).unwrap();
    assert_eq!(lab.snapshot(), before);
}

#[cfg(feature = "embedded-python")]
#[test]
fn freezer_comparison_uses_both_original_files() {
    let lab = Lab::new();
    lab.put(
        "freezer-compare.py",
        include_bytes!("../examples/python/freezer-compare.py"),
    );
    let manifest = lab.put(
        "freezer-compare.toybox",
        include_bytes!("../examples/python/freezer-compare.toybox"),
    );
    let old = [-200i16, -195, -175, -160, -181, -182];
    let mut new = old;
    new[5] = -170;
    let first = lab.put(
        "prior readings.bin",
        old.into_iter()
            .flat_map(i16::to_le_bytes)
            .collect::<Vec<_>>(),
    );
    let second = lab.put(
        "current readings.bin",
        new.into_iter()
            .flat_map(i16::to_le_bytes)
            .collect::<Vec<_>>(),
    );
    let before = lab.snapshot();
    let out = lab.pair(&manifest, &first, &second, &["--json"]);
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    assert!(out.stderr.is_empty());
    let result: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(result["ok"], true);
    assert_eq!(
        result["data"][0]["logs"],
        "{\"samples\":6,\"changed\":1,\"crossed_warm\":1,\"sum_delta_tenths\":12,\"max_abs_delta_tenths\":12}\n"
    );
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());
}

#[test]
fn paired_input_reports_the_failed_option_without_disclosing_paths() {
    use serde_json::{Value, json};

    let lab = Lab::new();
    lab.put(
        "job.wasm",
        wat::parse_str("(module (func (export \"_start\") nop))").unwrap(),
    );
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    let good_primary = lab.put("local primary.bin", [0, 0xff]);
    let large_aux = lab.put("local auxiliary.bin", [1, 2]);
    let missing_primary = lab.0.join("missing primary.bin");
    let missing_aux = lab.0.join("missing auxiliary.bin");
    let before = lab.snapshot();

    let reversed = [
        OsStr::new("run"),
        manifest.as_os_str(),
        OsStr::new("--aux-input-file"),
        missing_aux.as_os_str(),
        OsStr::new("--input-file"),
        missing_primary.as_os_str(),
        OsStr::new("--json"),
    ];
    for (out, code, message) in [
        (
            lab.cli(&reversed),
            "E_IO",
            "--input-file: input must be a readable, unchanged regular file",
        ),
        (
            lab.pair(
                &manifest,
                &good_primary,
                &missing_aux,
                &["--output-base64", "--json"],
            ),
            "E_IO",
            "--aux-input-file: input must be a readable, unchanged regular file",
        ),
        (
            lab.pair(
                &manifest,
                &good_primary,
                &large_aux,
                &["--storage", "3B", "--output-base64", "--json"],
            ),
            "E_SIZE",
            "--aux-input-file: input exceeds remaining combined file byte limit",
        ),
    ] {
        assert_eq!(out.status.code(), Some(1), "{out:?}");
        assert!(out.stderr.is_empty(), "{out:?}");
        let response: Value = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(
            response,
            json!({"ok":false,"error":{"code":code,"message":message}})
        );
        assert_eq!(lab.snapshot(), before);
        assert!(!lab.home().exists());
    }
}
