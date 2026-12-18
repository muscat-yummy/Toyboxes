//! Ordinary owned file-input fixtures; no provider or external host path.
#![cfg(all(
    target_pointer_width = "64",
    any(
        all(target_arch = "x86_64", target_os = "linux"),
        all(target_arch = "x86_64", target_os = "windows", target_env = "msvc"),
        all(target_arch = "aarch64", target_os = "macos"),
    )
))]

use serde_json::Value;
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::SystemTime;

struct Lab(PathBuf);

impl Lab {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let root = std::env::temp_dir().join(format!(
            "toyboxes-wasm-file-input-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&root).unwrap();
        Self(root)
    }

    fn put(&self, basename: &str, bytes: impl AsRef<[u8]>) -> PathBuf {
        let path = self.0.join(basename);
        fs::write(&path, bytes).unwrap();
        path
    }

    fn manifest(&self, fs_policy: &str) -> PathBuf {
        self.put(
            "ordinary.toybox",
            format!(
                "entry = \"ordinary.wasm\"\nruntime = \"wasm\"\nmemory = \"8MiB\"\nstorage = \"8KiB\"\ncpu = \"0.25core\"\nfuel = 100000\nfilesystem = \"{fs_policy}\"\nnetwork = \"deny\"\nrestart = \"never\"\n"
            ),
        )
    }

    fn home(&self) -> PathBuf {
        self.0.join("absent pool")
    }

    fn run(&self, manifest: &Path, input: &Path, more: &[&str]) -> Output {
        let mut command = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        command
            .current_dir(&self.0)
            .env_clear()
            .env("TOYBOXES_HOME", self.home())
            .env("TOYBOXES_PYTHON", self.0.join("unused override.wasm"))
            .env("PATH", "")
            .stdin(Stdio::null());
        #[cfg(windows)]
        for key in ["SystemRoot", "WINDIR"] {
            if let Some(value) = std::env::var_os(key) {
                command.env(key, value);
            }
        }
        command
            .arg("run")
            .arg(manifest)
            .arg("--input-file")
            .arg(input)
            .args(more)
            .arg("--json")
            .output()
            .unwrap()
    }

    fn snapshot(&self) -> BTreeMap<PathBuf, (Vec<u8>, SystemTime)> {
        fs::read_dir(&self.0)
            .unwrap()
            .map(|file| {
                let path = file.unwrap().path();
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

fn response(out: &Output, status: i32) -> Value {
    assert_eq!(out.status.code(), Some(status), "{out:?}");
    assert!(out.stderr.is_empty(), "{out:?}");
    serde_json::from_slice(&out.stdout).unwrap()
}

fn denied(out: &Output, code: &str) {
    let parsed = response(out, 1);
    assert_eq!(parsed["ok"], false);
    assert_eq!(parsed["error"]["code"], code, "{out:?}");
    assert!(parsed.get("data").is_none());
    let text = std::str::from_utf8(&out.stdout).unwrap();
    assert!(!text.contains("private-sample-sentinel"));
}

#[test]
fn ordinary_wasm_refuses_input_setup_and_capacity_before_any_guest_turn() {
    let lab = Lab::new();
    let input = lab.put("private-sample-sentinel.bin", [0, 0xfe, 0x81]);
    let absent = lab.0.join("private-sample-sentinel missing.bin");
    let manifest = lab.manifest("private");
    // This stock-valid body is never entered by any of the negative cases.
    lab.put(
        "ordinary.wasm",
        wat::parse_str(r#"(module (func (export "_start") unreachable))"#).unwrap(),
    );
    let before = lab.snapshot();
    denied(&lab.run(&manifest, &input, &["--storage", "2B"]), "E_SIZE");
    denied(&lab.run(&manifest, &absent, &[]), "E_IO");
    assert_eq!(lab.snapshot(), before);
    assert!(!lab.home().exists());

    fs::create_dir(lab.home()).unwrap();
    denied(&lab.run(&manifest, &absent, &[]), "E_STATE");
    assert_eq!(fs::read_dir(lab.home()).unwrap().count(), 0);
    fs::remove_dir(lab.home()).unwrap();
    assert_eq!(lab.snapshot(), before);

    let no_files = lab.manifest("none");
    denied(&lab.run(&no_files, &absent, &[]), "E_CONFIG");
    let manifest = lab.manifest("private");
    lab.put("ordinary.wasm", wat::parse_str("(module)").unwrap());
    denied(&lab.run(&manifest, &absent, &[]), "E_ENTRY");
    assert!(!lab.home().exists());
    assert_eq!(fs::read(input).unwrap(), [0, 0xfe, 0x81]);
}

#[test]
fn ordinary_wasm_sensor_summary_reads_only_the_two_explicit_inputs() {
    let lab = Lab::new();
    lab.put(
        "sensor-summary.wasm",
        wat::parse_str(include_str!("../examples/sensor-summary.wat")).unwrap(),
    );
    let manifest = lab.put(
        "sensor-summary.toybox",
        include_bytes!("../examples/sensor-summary.toybox"),
    );
    let samples = [-200i16, -195, -175, -160, -181, -182];
    for (last, warm, total) in [(-182i16, 2, -1093), (-170, 3, -1081)] {
        let mut readings = samples;
        readings[5] = last;
        assert_eq!(readings.iter().filter(|&&n| n > -180).count(), warm);
        assert_eq!(readings.iter().copied().sum::<i16>(), total);
        assert_eq!(readings.iter().min(), Some(&-200));
        assert_eq!(readings.iter().max(), Some(&-160));
        let payload: Vec<_> = readings.into_iter().flat_map(i16::to_le_bytes).collect();
        let input = lab.put("private-sample-sentinel.bin", payload);
        let before = lab.snapshot();
        let response = response(&lab.run(&manifest, &input, &[]), 0);
        let fuel = response["data"][0]["fuel_used"].as_u64().unwrap();
        assert!((1..=100_000_000).contains(&fuel));
        let expected = format!("samples=6 warm={warm} min=-200 max=-160 sum={total}\n");
        assert_eq!(
            response,
            serde_json::json!({"ok":true, "data":[{
                "name":"sensor-summary", "logs":expected, "fuel_used":fuel, "error":null
            }]})
        );
        println!("sensor-summary: fuel={fuel} log={expected:?}");
        assert!(!lab.home().exists());
        assert_eq!(lab.snapshot(), before);
    }
}
