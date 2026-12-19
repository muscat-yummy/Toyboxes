//! Normal owned-directory GNU output-file acceptance.
#![cfg(all(
    target_os = "linux",
    target_arch = "x86_64",
    target_env = "gnu",
    target_pointer_width = "64"
))]

use std::collections::BTreeMap;
use std::ffi::OsStr;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::SystemTime;

struct Lab(PathBuf);
impl Lab {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-direct-file-{}-{}",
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
        cmd.output().unwrap()
    }

    fn export(&self, manifest: &Path, dest: &Path, flags: &[&OsStr]) -> Output {
        let mut args = vec![
            OsStr::new("run"),
            manifest.as_os_str(),
            OsStr::new("--output-file"),
            dest.as_os_str(),
        ];
        args.extend_from_slice(flags);
        self.cli(&args)
    }

    fn snapshot(&self) -> BTreeMap<PathBuf, (Vec<u8>, SystemTime, u32)> {
        fs::read_dir(&self.0)
            .unwrap()
            .map(|item| {
                let path = item.unwrap().path();
                let meta = path.symlink_metadata().unwrap();
                assert!(meta.file_type().is_file());
                (
                    path.file_name().unwrap().into(),
                    (
                        fs::read(path).unwrap(),
                        meta.modified().unwrap(),
                        meta.permissions().mode(),
                    ),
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

fn success(out: Output) {
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    assert!(out.stdout.is_empty() && out.stderr.is_empty(), "{out:?}");
}

fn failed(out: Output, code: &str, status: i32) {
    assert_eq!(out.status.code(), Some(status), "{out:?}");
    assert!(out.stdout.is_empty(), "{out:?}");
    let stderr = std::str::from_utf8(&out.stderr).unwrap();
    assert!(stderr.starts_with(&format!("{code}: ")), "{out:?}");
}

fn writer(trap: &str) -> Vec<u8> {
    wat::parse_str(format!(
        r#"(module
            (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
            (memory (export "memory") 1 1)
            (data (i32.const 0) "output")
            (data (i32.const 16) "\00\ff")
            (func (export "_start")
                (if (i32.ne (call $write (i32.const 0) (i32.const 6) (i32.const 16) (i32.const 2)) (i32.const 2))
                    (then unreachable))
                {trap}))"#
    )).unwrap()
}

#[test]
fn publishes_exact_binary_and_preserves_existing_destination() {
    let lab = Lab::new();
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    let dest = lab.0.join("result bytes.bin");
    lab.put("job.wasm", writer(""));
    let mut before = lab.snapshot();
    success(lab.export(&manifest, &dest, &[]));
    assert_eq!(fs::read(&dest).unwrap(), [0, 0xff]);
    assert_eq!(fs::metadata(&dest).unwrap().permissions().mode() & 0o077, 0);
    let after = lab.snapshot();
    before.insert(
        "result bytes.bin".into(),
        after[Path::new("result bytes.bin")].clone(),
    );
    assert_eq!(after, before);

    // A valid guest that would trap makes E_EXISTS, rather than E_TRAP,
    // a witness that the existing destination vetoes guest execution.
    lab.put("job.wasm", writer("unreachable"));
    let before = lab.snapshot();
    failed(lab.export(&manifest, &dest, &[]), "E_EXISTS", 1);
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());
}

#[test]
fn normal_guest_and_policy_failures_leave_no_destination_or_staging() {
    let lab = Lab::new();
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    lab.put("job.wasm", writer("unreachable"));
    let dest = lab.0.join("absent.bin");
    let before = lab.snapshot();
    failed(lab.export(&manifest, &dest, &[]), "E_TRAP", 1);
    assert_eq!(lab.snapshot(), before);

    let input = lab.put("ordinary oversized input.bin", vec![0; 4097]);
    let before = lab.snapshot();
    failed(
        lab.export(
            &manifest,
            &dest,
            &[OsStr::new("--input-file"), input.as_os_str()],
        ),
        "E_SIZE",
        1,
    );
    assert_eq!(lab.snapshot(), before);
    failed(lab.export(&manifest, &lab.home(), &[]), "E_STATE", 1);
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());

    let manifest = lab.manifest("job.wasm", "wasm", "none");
    let before = lab.snapshot();
    failed(lab.export(&manifest, &dest, &[]), "E_CONFIG", 1);
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());
}

#[test]
fn misplaced_conflicting_and_incomplete_flags_do_not_create_output() {
    let lab = Lab::new();
    let manifest = lab.0.join("missing.toybox");
    let dest = lab.0.join("absent.bin");
    for args in [
        vec![
            OsStr::new("run"),
            manifest.as_os_str(),
            OsStr::new("--output-file"),
        ],
        vec![
            OsStr::new("start"),
            OsStr::new("name"),
            OsStr::new("--output-file"),
            dest.as_os_str(),
        ],
        vec![
            OsStr::new("run"),
            OsStr::new("missing.wasm"),
            OsStr::new("--output-file"),
            dest.as_os_str(),
        ],
    ] {
        failed(lab.cli(&args), "E_USAGE", 2);
    }
    for flag in ["--output-stdout", "--output-base64", "--json"] {
        failed(
            lab.export(&manifest, &dest, &[OsStr::new(flag)]),
            "E_USAGE",
            2,
        );
    }
    failed(
        lab.export(
            &manifest,
            &dest,
            &[OsStr::new("--output-file"), dest.as_os_str()],
        ),
        "E_USAGE",
        2,
    );
    assert!(lab.snapshot().is_empty());
}

#[cfg(feature = "embedded-python")]
#[test]
fn source_python_freezer_exports_its_binary_result_without_redirection() {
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
        "owned readings.bin",
        include_bytes!("../examples/python/freezer-a.bin"),
    );
    let dest = lab.0.join("converted readings.bin");
    let mut before = lab.snapshot();
    success(lab.export(
        &manifest,
        &dest,
        &[OsStr::new("--input-file"), input.as_os_str()],
    ));
    assert_eq!(
        fs::read(&dest).unwrap(),
        [
            0xff, 0x38, 0xff, 0x3d, 0xff, 0x51, 0xff, 0x60, 0xff, 0x4b, 0xff, 0x4a
        ]
    );
    assert_eq!(fs::metadata(&dest).unwrap().permissions().mode() & 0o077, 0);
    let after = lab.snapshot();
    before.insert(
        "converted readings.bin".into(),
        after[Path::new("converted readings.bin")].clone(),
    );
    assert_eq!(after, before);
    assert!(!lab.home().exists());
}
