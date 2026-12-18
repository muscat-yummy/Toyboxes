//! Owned native CLI fixtures. Never accesses user files or a provider.
#![cfg(all(
    target_pointer_width = "64",
    any(
        all(target_arch = "x86_64", target_os = "linux"),
        all(target_arch = "x86_64", target_os = "windows", target_env = "msvc"),
        all(target_arch = "aarch64", target_os = "macos"),
    )
))]

use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};

const PACK: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/runtimes/python/pocketpy.wasm");
const FREEZER: &str = concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/examples/python/freezer-summary.toybox"
);
const FIXTURE: &str = "import toyboxes\nprint(len(toyboxes.read('input')))\n";

struct Lab(PathBuf);
impl Lab {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-private-input-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed),
        ));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }

    fn file(&self, name: &str, bytes: impl AsRef<[u8]>) -> PathBuf {
        let path = self.0.join(name);
        fs::write(&path, bytes).unwrap();
        path
    }

    fn manifest(&self, storage: &str, fs_policy: &str) -> PathBuf {
        self.file(
            "reading.toybox",
            format!(
                "name=\"reading\"\nentry=\"owned.py\"\nruntime=\"python\"\nmemory=\"32MiB\"\nstorage=\"{storage}\"\nfilesystem=\"{fs_policy}\"\ncpu=\"1core\"\nnetwork=\"deny\"\nrestart=\"never\"\n"
            ),
        )
    }

    fn home(&self) -> PathBuf {
        self.0.join("owned-pool")
    }

    fn cmd(&self) -> Command {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        cmd.current_dir(&self.0)
            .env_clear()
            .env("PATH", "")
            .env("TOYBOXES_HOME", self.home())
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
        cmd
    }

    fn run(&self, manifest: &Path, file: &Path) -> Output {
        self.cmd()
            .args(["run"])
            .arg(manifest)
            .arg("--input-file")
            .arg(file)
            .arg("--json")
            .output()
            .unwrap()
    }
}
impl Drop for Lab {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn envelope(out: &Output, status: i32) -> Value {
    assert_eq!(out.status.code(), Some(status), "{out:?}");
    assert!(out.stderr.is_empty(), "{out:?}");
    serde_json::from_slice(&out.stdout).unwrap()
}

fn report(out: &Output, name: &str, logs: &str) -> u64 {
    let value = envelope(out, 0);
    assert_eq!(value["ok"], true);
    let rows = value["data"].as_array().unwrap();
    assert_eq!(rows.len(), 1);
    let row = &rows[0];
    assert_eq!(row["name"], name);
    assert_eq!(row["logs"], logs);
    assert!(row.get("error").is_some_and(Value::is_null));
    let fuel = row["fuel_used"].as_u64().unwrap();
    assert!((1..=100_000_000).contains(&fuel));
    println!("{name}: fuel={fuel} log={logs:?}");
    fuel
}

fn refusal(out: &Output, code: &str, status: i32) {
    let value = envelope(out, status);
    assert_eq!(value["ok"], false);
    assert_eq!(value["error"]["code"], code, "{out:?}");
    assert!(value.get("data").is_none());
    let raw = std::str::from_utf8(&out.stdout).unwrap();
    assert!(!raw.contains("toyboxes-private-input-"));
    assert!(!raw.contains("owned-sentinel"));
}

#[test]
fn freezer_report_uses_successive_explicit_inputs() {
    let lab = Lab::new();
    let values = [-200i16, -195, -175, -160, -181, -182];
    for (last, expected) in [
        (
            -182i16,
            "{\"samples\":6,\"warm_samples\":2,\"min_tenths\":-200,\"max_tenths\":-160,\"sum_tenths\":-1093}\n",
        ),
        (
            -170i16,
            "{\"samples\":6,\"warm_samples\":3,\"min_tenths\":-200,\"max_tenths\":-160,\"sum_tenths\":-1081}\n",
        ),
    ] {
        let mut values = values;
        values[5] = last;
        let bytes: Vec<_> = values.into_iter().flat_map(i16::to_le_bytes).collect();
        let input = lab.file("owned-sentinel input.bin", &bytes);
        report(
            &lab.run(Path::new(FREEZER), &input),
            "freezer-summary",
            expected,
        );
        assert_eq!(fs::read(&input).unwrap(), bytes);
        assert!(!lab.home().exists());
        assert!(!lab.0.join("input").exists());
    }
}

#[test]
fn empty_and_binary_inputs_at_storage_and_transfer_boundaries() {
    let lab = Lab::new();
    lab.file("owned.py", FIXTURE);
    for (count, storage) in [(0, "1B"), (4097, "4097B"), (65536, "96KiB")] {
        let mut bytes = vec![0xa5; count];
        if count != 0 {
            bytes[0] = 0;
        }
        let input = lab.file("owned-sentinel input.bin", &bytes);
        let manifest = lab.manifest(storage, "private");
        report(
            &lab.run(&manifest, &input),
            "reading",
            &format!("{count}\n"),
        );
        assert_eq!(fs::read(input).unwrap(), bytes);
        assert!(!lab.home().exists());
    }
    for (count, storage) in [(4097, "4096B"), (65537, "96KiB")] {
        let input = lab.file("owned-sentinel input.bin", vec![0xa5; count]);
        refusal(
            &lab.run(&lab.manifest(storage, "private"), &input),
            "E_SIZE",
            1,
        );
    }
}

#[test]
fn invalid_input_or_setup_is_refused_before_guest_run() {
    let lab = Lab::new();
    let script = lab.file("owned.py", "print('ordinary witness must not run')\n");
    let entry = lab.manifest("1KiB", "private");
    let file = lab.file("owned-sentinel input.bin", b"abc");
    let missing = lab.0.join("owned-sentinel missing.bin");
    let link = lab.0.join("owned-sentinel link.bin");
    for path in [&missing, &lab.0] {
        refusal(&lab.run(&entry, path), "E_IO", 1);
    }
    #[cfg(unix)]
    {
        std::os::unix::fs::symlink(&file, &link).unwrap();
        refusal(&lab.run(&entry, &link), "E_IO", 1);
    }
    #[cfg(windows)]
    match std::os::windows::fs::symlink_file(&file, &link) {
        Ok(()) => {
            refusal(&lab.run(&entry, &link), "E_IO", 1);
            println!("Windows local owned final reparse refusal verified");
        }
        Err(error) if error.raw_os_error() == Some(1314) => {
            println!(
                "Windows local owned final reparse refusal not exercised: missing symlink privilege"
            );
        }
        Err(error) => panic!("owned final symlink setup failed: {error}"),
    }
    refusal(
        &lab.run(&lab.manifest("1KiB", "none"), &file),
        "E_CONFIG",
        1,
    );
    let wasm = Path::new(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/examples/hello.toybox"
    ));
    refusal(&lab.run(wasm, &file), "E_CONFIG", 1);
    for flags in [
        vec!["--input-file"],
        vec!["--input-file", "unused", "--input-file", "unused"],
    ] {
        let out = lab
            .cmd()
            .arg("run")
            .arg(&entry)
            .args(flags)
            .arg("--json")
            .output()
            .unwrap();
        refusal(&out, "E_USAGE", 2);
    }
    refusal(&lab.run(&script, &file), "E_USAGE", 2);
    for args in [
        &["init", "--input-file"][..],
        &["start", "reading", "--input-file"][..],
    ] {
        let out = lab
            .cmd()
            .args(args)
            .arg(&file)
            .arg("--json")
            .output()
            .unwrap();
        refusal(&out, "E_USAGE", 2);
    }
    assert!(!lab.home().exists());
    let home = lab.home();
    fs::create_dir(&home).unwrap();
    let entry = lab.manifest("1KiB", "private");
    refusal(&lab.run(&entry, &missing), "E_STATE", 1);
    assert_eq!(fs::read_dir(home).unwrap().count(), 0);
    assert_eq!(fs::read(file).unwrap(), b"abc");
}

#[test]
fn private_overwrite_charges_storage_and_legacy_report_is_unchanged() {
    let lab = Lab::new();
    lab.file(
        "owned.py",
        r#"import toyboxes
original = toyboxes.read('input')
assert original == b'abcd'
quota_rejected = False
try:
    toyboxes.write('extra', b'x')
except RuntimeError:
    quota_rejected = True
assert quota_rejected
assert toyboxes.read('extra') is None
toyboxes.write('input', b'a')
toyboxes.write('extra', b'xyz')
print(len(toyboxes.read('input')) + len(toyboxes.read('extra')))
"#,
    );
    let input = lab.file("owned-sentinel input.bin", b"abcd");
    report(
        &lab.run(&lab.manifest("4B", "private"), &input),
        "reading",
        "4\n",
    );
    assert_eq!(fs::read(&input).unwrap(), b"abcd");
    assert!(!lab.0.join("input").exists());
    assert!(!lab.0.join("extra").exists());
    let legacy = lab
        .cmd()
        .args([
            "run",
            concat!(env!("CARGO_MANIFEST_DIR"), "/examples/python/report.toybox"),
            "--json",
        ])
        .output()
        .unwrap();
    report(&legacy, "report", "Above 34 : [37]\n");
    assert!(!lab.home().exists());
}
