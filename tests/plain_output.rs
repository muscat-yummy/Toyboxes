//! Real CLI output for ordinary local finite Wasm reports.
use serde_json::{Value, json};
use std::fs;
use std::path::PathBuf;
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

const HELLO: &[u8] = include_bytes!("../examples/hello.wasm");
const GREETING: &str = "Hello, ToyBoxes!\n";

struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "toyboxes-plain-output-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed),
        ));
        fs::create_dir(&path).unwrap();
        let work = Self(path);
        fs::create_dir(work.0.join("empty-path")).unwrap();
        work
    }

    fn run(&self, json: bool) -> Output {
        let mut command = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        command
            .current_dir(&self.0)
            .env_clear()
            .env("HOME", &self.0)
            .env("PATH", self.0.join("empty-path"))
            .env("LC_ALL", "C")
            .env("TOYBOXES_HOME", self.0.join("untouched-pool"))
            .args([
                "run",
                "message.wasm",
                "--memory",
                "8MiB",
                "--storage",
                "0B",
                "--cpu",
                "0.25core",
            ]);
        #[cfg(windows)]
        for key in ["SystemRoot", "WINDIR"] {
            if let Some(value) = std::env::var_os(key) {
                command.env(key, value);
            }
        }
        if json {
            command.arg("--json");
        }
        let output = command.output().unwrap();
        assert!(
            output.status.success() && output.stderr.is_empty(),
            "{output:?}"
        );
        assert!(!self.0.join("untouched-pool").exists());
        output
    }

    fn equivalent(&self, wasm: &[u8], original: &str, human: &str) -> u64 {
        let entry = self.0.join("message.wasm");
        fs::write(&entry, wasm).unwrap();
        let before = entry.metadata().unwrap().modified().unwrap();
        assert_eq!(self.run(false).stdout, human.as_bytes());
        let result = self.run(true);
        assert_eq!(result.stdout.last(), Some(&b'\n'));
        assert_eq!(result.stdout.split(|&b| b == b'\n').count(), 2);
        let received: Value = serde_json::from_slice(&result.stdout).unwrap();
        let fuel = received["data"][0]["fuel_used"].as_u64().unwrap();
        assert!(fuel > 0);
        assert_eq!(
            received,
            json!({"ok":true,"data":[{
                "name":"run","fuel_used":fuel,"logs":original,"error":null,
            }]})
        );
        assert_eq!(fs::read(&entry).unwrap(), wasm);
        assert_eq!(entry.metadata().unwrap().modified().unwrap(), before);
        assert_eq!(fs::read_dir(&self.0).unwrap().count(), 2);
        fuel
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn log_guest(text: &str) -> Vec<u8> {
    use std::fmt::Write;
    let data = text.as_bytes().iter().fold(String::new(), |mut out, b| {
        write!(out, "\\{b:02x}").unwrap();
        out
    });
    wat::parse_str(format!(
        r#"(module
            (import "toyboxes" "log" (func (param i32 i32) (result i32)))
            (memory (export "memory") 1 1)
            (data (i32.const 0) "{data}")
            (func (export "_start") i32.const 0 i32.const {} call 0 drop))"#,
        text.len(),
    ))
    .unwrap()
}

#[test]
fn stock_hello_keeps_the_exact_plain_and_json_result() {
    assert_eq!(Scratch::new().equivalent(HELLO, GREETING, GREETING), 70);
}

#[test]
fn ordinary_guest_log_json_stays_raw_while_plain_escapes_controls() {
    let work = Scratch::new();
    for (raw, expected) in [
        ("", ""),
        (
            "北口\t7\r\n川\u{7f}\u{85}2",
            "北口\t7\\r\n川\\u{7f}\\u{85}2\n",
        ),
        ("\u{85}🚉\t西\n", "\\u{85}🚉\t西\n"),
    ] {
        let wasm = log_guest(raw);
        work.equivalent(&wasm, raw, expected);
    }
}
