//! Only finite, owned binary input and already-open subprocess pipes.
#![cfg(all(
    target_pointer_width = "64",
    any(
        all(target_arch = "x86_64", target_os = "linux"),
        all(target_arch = "aarch64", target_os = "macos"),
    )
))]

use std::fs;
use std::io::{ErrorKind, Seek, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Output, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};

const INPUT: [u8; 4] = [0, 0xff, 0x41, 0x80];

struct Lab(PathBuf);
impl Lab {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-private-stdin-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed),
        ));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }

    fn put(&self, name: &str, data: impl AsRef<[u8]>) {
        fs::write(self.0.join(name), data).unwrap();
    }

    fn fixture(&self, name: &str, wat: &str) -> PathBuf {
        self.put(&format!("{name}.wasm"), wat::parse_str(wat).unwrap());
        self.put(
            &format!("{name}.toybox"),
            format!(
                "entry = \"{name}.wasm\"\nruntime = \"wasm\"\nmemory = \"8MiB\"\nstorage = \"4KiB\"\ncpu = \"1core\"\nfuel = 100000\nfilesystem = \"private\"\nnetwork = \"deny\"\nrestart = \"never\"\n"
            ),
        );
        self.0.join(format!("{name}.toybox"))
    }

    fn cmd(&self, recipe: &Path, flags: &[&str]) -> Command {
        let mut child = Command::new(env!("CARGO_BIN_EXE_toyboxes"));
        child
            .current_dir(&self.0)
            .env_clear()
            .env("PATH", "")
            .env("TOYBOXES_HOME", self.0.join("absent pool"))
            .arg("run")
            .arg(recipe)
            .args(flags)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        child
    }

    fn run(&self, recipe: &Path, flags: &[&str], bytes: &[u8]) -> Output {
        let mut child = OwnedChild::spawn(self.cmd(recipe, flags).stdin(Stdio::piped()));
        let mut writer = child.child().stdin.take().unwrap();
        if let Err(err) = writer.write_all(bytes) {
            assert_eq!(err.kind(), ErrorKind::BrokenPipe);
        }
        drop(writer);
        child.output()
    }

    fn snapshot(&self) -> std::collections::BTreeMap<PathBuf, (Vec<u8>, std::time::SystemTime)> {
        fs::read_dir(&self.0)
            .unwrap()
            .map(|entry| {
                let p = entry.unwrap().path();
                let metadata = p.symlink_metadata().unwrap();
                assert!(metadata.file_type().is_file(), "{p:?}");
                (
                    p.file_name().unwrap().into(),
                    (fs::read(p).unwrap(), metadata.modified().unwrap()),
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

struct OwnedChild(Option<Child>);
impl OwnedChild {
    fn spawn(command: &mut Command) -> Self {
        Self(Some(command.spawn().unwrap()))
    }

    fn child(&mut self) -> &mut Child {
        self.0.as_mut().unwrap()
    }

    fn output(mut self) -> Output {
        self.0.take().unwrap().wait_with_output().unwrap()
    }
}
impl Drop for OwnedChild {
    fn drop(&mut self) {
        if let Some(child) = self.0.as_mut() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn exact(result: Output, bytes: &[u8]) {
    assert_eq!(result.status.code(), Some(0), "{result:?}");
    assert_eq!(result.stdout, bytes, "{result:?}");
    assert!(result.stderr.is_empty(), "{result:?}");
}

fn failure(result: Output, code: &str, exit: i32) {
    assert_eq!(result.status.code(), Some(exit), "{result:?}");
    assert!(result.stdout.is_empty(), "{result:?}");
    let message = std::str::from_utf8(&result.stderr).unwrap();
    assert!(message.starts_with(&format!("{code}: ")), "{result:?}");
    assert!(!message.contains("toyboxes-private-stdin-"));
}

#[test]
fn binary_output_from_one_child_is_explicit_input_to_another() {
    let lab = Lab::new();
    let produce = lab.fixture(
        "produce",
        r#"(module
            (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
            (memory (export "memory") 1 1)
            (data (i32.const 0) "output\00\ffA\80")
            (func (export "_start")
                (if (i32.ne (call $write (i32.const 0) (i32.const 6) (i32.const 6) (i32.const 4)) (i32.const 4))
                  (then unreachable))))"#,
    );
    let consume = lab.fixture(
        "consume",
        r#"(module
            (import "toyboxes" "read" (func $read (param i32 i32 i32 i32) (result i32)))
            (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
            (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
            (memory (export "memory") 1 1)
            (data (i32.const 0) "inputoutputnormal log")
            (func (export "_start")
                (if (i32.ne (call $read (i32.const 0) (i32.const 5) (i32.const 30) (i32.const 4)) (i32.const 4))
                  (then unreachable))
                (i32.store16 (i32.const 34) (i32.load16_u (i32.const 32)))
                (i32.store16 (i32.const 36) (i32.load16_u (i32.const 30)))
                (if (i32.ne (call $write (i32.const 5) (i32.const 6) (i32.const 34) (i32.const 4)) (i32.const 4))
                  (then unreachable))
                (drop (call $log (i32.const 11) (i32.const 10)))))"#,
    );
    let before = lab.snapshot();
    let mut producer = OwnedChild::spawn(&mut lab.cmd(&produce, &["--output-stdout"]));
    let pipe = producer.child().stdout.take().unwrap();
    let consumer = OwnedChild::spawn(
        lab.cmd(&consume, &["--output-stdout", "--input-stdin"])
            .stdin(pipe),
    );
    exact(consumer.output(), &[0x41, 0x80, 0, 0xff]);
    exact(producer.output(), b""); // Producer stdout was transferred to consumer.
    assert_eq!(lab.snapshot(), before);
}

#[test]
fn empty_explicit_pipe_is_a_file_but_ordinary_run_does_not_stage_stdin() {
    let lab = Lab::new();
    let recipe = lab.fixture(
        "empty",
        r#"(module
            (import "toyboxes" "read" (func $read (param i32 i32 i32 i32) (result i32)))
            (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
            (memory (export "memory") 1 1)
            (data (i32.const 0) "inputoutputE")
            (func (export "_start") (local $n i32)
                (local.set $n (call $read (i32.const 0) (i32.const 5) (i32.const 32) (i32.const 1)))
                (if (i32.eq (local.get $n) (i32.const -2)) (then (i32.store8 (i32.const 11) (i32.const 78))))
                (if (i32.and (i32.ne (local.get $n) (i32.const 0)) (i32.ne (local.get $n) (i32.const -2)))
                  (then unreachable))
                (drop (call $write (i32.const 5) (i32.const 6) (i32.const 11) (i32.const 1)))))"#,
    );
    let before = lab.snapshot();
    exact(
        lab.run(&recipe, &["--input-stdin", "--output-stdout"], b""),
        b"E",
    );
    exact(lab.run(&recipe, &["--output-stdout"], &INPUT), b"N");
    assert_eq!(lab.snapshot(), before);
}

#[test]
fn stdin_usage_preparation_and_quota_fail_before_guest_output() {
    let lab = Lab::new();
    let valid = lab.fixture(
        "not-run",
        r#"(module (func (export "_start") unreachable))"#,
    );
    let invalid = lab.fixture("no-entry", "(module)");
    lab.put("ordinary payload.bin", vec![0x52; 65_538]);
    let mut input = fs::File::open(lab.0.join("ordinary payload.bin")).unwrap();
    let before = lab.snapshot();
    failure(
        lab.run(
            &valid,
            &["--input-stdin", "--storage", "3B", "--output-stdout"],
            &INPUT,
        ),
        "E_SIZE",
        1,
    );
    failure(
        lab.run(
            &invalid,
            &["--input-stdin", "--storage", "3B", "--output-stdout"],
            &INPUT,
        ),
        "E_ENTRY",
        1,
    );
    let overflow = OwnedChild::spawn(
        lab.cmd(
            &valid,
            &["--input-stdin", "--storage", "128KiB", "--output-stdout"],
        )
        .stdin(input.try_clone().unwrap()),
    )
    .output();
    failure(overflow, "E_SIZE", 1);
    assert_eq!(input.stream_position().unwrap(), 65_537);

    let missing = lab.0.join("missing.toybox");
    for flags in [
        &["--input-stdin", "--input-stdin", "--output-stdout"][..],
        &[
            "--input-stdin",
            "--input-file",
            "ordinary.bin",
            "--output-stdout",
        ][..],
    ] {
        failure(lab.run(&missing, flags, b""), "E_USAGE", 2);
    }
    failure(
        lab.run(
            Path::new("missing.wasm"),
            &["--input-stdin", "--output-stdout"],
            b"",
        ),
        "E_USAGE",
        2,
    );
    assert_eq!(lab.snapshot(), before);
}
