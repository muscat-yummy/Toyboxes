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

const PACK: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/runtimes/python/pocketpy.wasm");
const INPUT: [u8; 4] = [0, 0xff, 0x41, 0x80];

struct Lab(PathBuf);
impl Lab {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-output-{}-{}",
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
        if !cfg!(feature = "embedded-python") {
            cmd.env("TOYBOXES_PYTHON", PACK);
        }
        cmd.output().unwrap()
    }

    fn export(&self, manifest: &Path) -> Output {
        self.cli(&[
            OsStr::new("run"),
            manifest.as_os_str(),
            OsStr::new("--output-stdout"),
        ])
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
    assert!(!text.contains("toyboxes-output-"));
}

const WRITE_WAT: &str = r#"
(module
  (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
  (memory (export "memory") 1 1)
  (data (i32.const 0) "output")
  (data (i32.const 16) "\00\ff")
  (func (export "_start")
    BODY))
"#;

#[test]
fn export_distinguishes_empty_missing_and_trap_after_write() {
    let lab = Lab::new();
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    for (body, failure) in [
        (
            "(drop (call $write (i32.const 0) (i32.const 6) (i32.const 16) (i32.const 0)))",
            None,
        ),
        ("", Some("E_NOT_FOUND")),
        (
            "(drop (call $write (i32.const 0) (i32.const 6) (i32.const 16) (i32.const 2))) unreachable",
            Some("E_TRAP"),
        ),
    ] {
        lab.put(
            "job.wasm",
            wat::parse_str(WRITE_WAT.replace("BODY", body)).unwrap(),
        );
        let before = lab.snapshot();
        let out = lab.export(&manifest);
        if let Some(code) = failure {
            refused(out, 1, code);
        } else {
            exported(out, b"");
        }
        assert_eq!(lab.snapshot(), before);
        assert!(!lab.home().exists());
    }
}

#[test]
fn export_cli_rejects_usage_policy_and_existing_pool_without_output() {
    let lab = Lab::new();
    let missing = lab.0.join("missing.toybox");
    for args in [
        vec![
            OsStr::new("run"),
            missing.as_os_str(),
            OsStr::new("--output-stdout"),
            OsStr::new("--json"),
        ],
        vec![
            OsStr::new("run"),
            missing.as_os_str(),
            OsStr::new("--output-stdout"),
            OsStr::new("--output-stdout"),
        ],
        vec![OsStr::new("init"), OsStr::new("--output-stdout")],
    ] {
        refused(lab.cli(&args), 2, "E_USAGE");
    }
    for direct in ["missing.py", "missing.wasm"] {
        refused(lab.export(Path::new(direct)), 2, "E_USAGE");
    }
    lab.put(
        "job.wasm",
        wat::parse_str("(module (func (export \"_start\") unreachable))").unwrap(),
    );
    let no_files = lab.manifest("job.wasm", "wasm", "none");
    refused(lab.export(&no_files), 1, "E_CONFIG");
    let private = lab.manifest("job.wasm", "wasm", "private");
    let files_before = lab.snapshot();
    fs::create_dir(lab.home()).unwrap();
    refused(lab.export(&private), 1, "E_STATE");
    assert_eq!(fs::read_dir(lab.home()).unwrap().count(), 0);
    fs::remove_dir(lab.home()).unwrap();
    assert_eq!(lab.snapshot(), files_before);
}

#[test]
fn wasm_transforms_binary_input_without_mixing_guest_logs() {
    let lab = Lab::new();
    let source = r#"(module
        (import "toyboxes" "read" (func $read (param i32 i32 i32 i32) (result i32)))
        (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
        (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
        (memory (export "memory") 1 1)
        (data (i32.const 0) "inputoutputordinary guest log marker")
        (func (export "_start")
            (if (i32.ne (call $read (i32.const 0) (i32.const 5) (i32.const 64) (i32.const 4)) (i32.const 4))
              (then unreachable))
            (i32.store16 (i32.const 68) (i32.load16_u (i32.const 66)))
            (i32.store16 (i32.const 70) (i32.load16_u (i32.const 64)))
            (if (i32.ne (call $write (i32.const 5) (i32.const 6) (i32.const 68) (i32.const 4)) (i32.const 4))
              (then unreachable))
            (drop (call $log (i32.const 11) (i32.const 25)))))"#;
    lab.put("job.wasm", wat::parse_str(source).unwrap());
    let manifest = lab.manifest("job.wasm", "wasm", "private");
    let input = lab.put("sample payload.bin", INPUT);
    let before = lab.snapshot();
    let expected = [&INPUT[2..], &INPUT[..2]].concat();
    exported(
        lab.cli(&[
            OsStr::new("run"),
            manifest.as_os_str(),
            OsStr::new("--output-stdout"),
            OsStr::new("--input-file"),
            input.as_os_str(),
        ]),
        &expected,
    );
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());
}

#[test]
fn source_python_example_preserves_exact_big_endian_binary_result() {
    let lab = Lab::new();
    lab.put(
        "freezer-big-endian.py",
        include_bytes!("../examples/python/freezer-big-endian.py"),
    );
    let manifest = lab.put(
        "freezer-big-endian.toybox",
        include_bytes!("../examples/python/freezer-big-endian.toybox"),
    );
    let readings = [-200i16, -195, -175, -160, -181, -182];
    let le: Vec<_> = readings.into_iter().flat_map(i16::to_le_bytes).collect();
    let be: Vec<_> = readings.into_iter().flat_map(i16::to_be_bytes).collect();
    // Independent integer serialization plus literal binary oracle.
    assert_eq!(
        be,
        [
            0xff, 0x38, 0xff, 0x3d, 0xff, 0x51, 0xff, 0x60, 0xff, 0x4b, 0xff, 0x4a
        ]
    );
    let input = lab.put("freezer source.bin", le);
    let before = lab.snapshot();
    exported(
        lab.cli(&[
            OsStr::new("run"),
            manifest.as_os_str(),
            OsStr::new("--input-file"),
            input.as_os_str(),
            OsStr::new("--output-stdout"),
        ]),
        &be,
    );
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());
}
