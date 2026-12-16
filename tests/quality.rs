//! Black-box conformance checks against the public SDK, using small, finite guests.
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};
use toyboxes::{Limits, Managed, Session, Spec, config};

struct Lab {
    dir: PathBuf,
    host: Managed,
}

impl Lab {
    fn new(limits: Limits) -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-quality-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&dir).unwrap();
        let host = Managed::new(dir.join("pool"));
        host.init(limits).unwrap();
        Self { dir, host }
    }

    fn guest(&self, name: &str, wat: &str) -> Spec {
        let path = self.dir.join(format!("{name}.wasm"));
        fs::write(&path, wat::parse_str(wat).unwrap()).unwrap();
        let mut spec = config::direct(&path).unwrap();
        spec.name = name.into();
        spec
    }

    fn assert_idle(&self) {
        let stats = self.host.stats().unwrap();
        assert_eq!(stats.running, 0);
        assert_eq!(
            (stats.used.memory, stats.used.storage, stats.used.cpu),
            (0, 0, 0)
        );
    }
}

impl Drop for Lab {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}

const HELLO: &str = include_str!("../examples/hello.wat");
// Finite even in the absence of metering; much more work than one regular turn.
const COUNTDOWN: &str = r#"(module
    (func (export "_start") (local $count i32)
      (local.set $count (i32.const 1000000))
      (loop $next
        (br_if $next (local.tee $count (i32.sub (local.get $count) (i32.const 1)))))))"#;

#[test]
fn exact_pool_capacity_and_one_unit_short() {
    let each = Limits::default();
    let both = Limits {
        memory: 2 * each.memory,
        storage: 2 * each.storage,
        cpu: 2 * each.cpu,
    };
    for (limits, fits) in [
        (both, true),
        (
            Limits {
                memory: both.memory - 1,
                ..both
            },
            false,
        ),
        (
            Limits {
                storage: both.storage - 1,
                ..both
            },
            false,
        ),
        (
            Limits {
                cpu: both.cpu - 1,
                ..both
            },
            false,
        ),
    ] {
        let lab = Lab::new(limits);
        for name in ["a", "b"] {
            lab.host.create(lab.guest(name, HELLO)).unwrap();
        }
        let batch = lab.host.start(&["a".into(), "b".into()]);
        if fits {
            let reports = batch.unwrap();
            assert_eq!(reports.len(), 2);
            assert!(reports.iter().all(|r| r.error.is_none()));
        } else {
            assert_eq!(batch.unwrap_err().code, "E_POOL", "{limits:?}");
            assert!(
                lab.host
                    .list()
                    .unwrap()
                    .iter()
                    .all(|r| r.state == "created")
            );
            // A failed group must leave the complete pool available.
            let single = lab.host.start(&["b".into()]).unwrap();
            assert_eq!(single[0].logs, "Hello, ToyBoxes!\n");
        }
        lab.assert_idle();
    }
}

#[test]
fn private_state_even_with_identical_paths_and_environment_keys() {
    // Each invocation starts with no "note", writes its own 4 bytes and reads them back.
    // A missing key, existing file or failed transfer is an assertion failure in this guest.
    const NOTE: &str = r#"(module
      (import "toyboxes" "env"   (func $env   (param i32 i32 i32 i32) (result i32)))
      (import "toyboxes" "read"  (func $read  (param i32 i32 i32 i32) (result i32)))
      (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
      (import "toyboxes" "log"   (func $log   (param i32 i32) (result i32)))
      (memory (export "memory") 1)
      (data (i32.const 0) "TONEnote")
      (func $check (param i32 i32)
        (if (i32.ne (local.get 0) (local.get 1)) (then unreachable)))
      (func (export "_start")
        (call $check (call $read (i32.const 4) (i32.const 4) (i32.const 0) (i32.const 0)) (i32.const -2))
        (call $check (call $env (i32.const 0) (i32.const 4) (i32.const 8) (i32.const 4)) (i32.const 4))
        (call $check (call $write (i32.const 4) (i32.const 4) (i32.const 8) (i32.const 4)) (i32.const 4))
        (call $check (call $read (i32.const 4) (i32.const 4) (i32.const 12) (i32.const 4)) (i32.const 4))
        (call $check (call $log (i32.const 12) (i32.const 4)) (i32.const 4))))"#;
    let lab = Lab::new(Limits::pool_default());
    for (name, tone) in [("one", "blue"), ("two", "pink")] {
        let mut guest = lab.guest(name, NOTE);
        guest.env.insert("TONE".into(), tone.into());
        lab.host.create(guest).unwrap();
    }
    let reports = lab.host.start(&["one".into(), "two".into()]).unwrap();
    assert_eq!(reports.len(), 2);
    for report in reports {
        assert_eq!(report.error, None);
        assert_eq!(
            report.logs,
            if report.name == "one" { "blue" } else { "pink" }
        );
        assert_eq!(lab.host.logs(&report.name).unwrap(), report.logs);
    }
    let again = lab.host.restart("one").unwrap();
    assert_eq!(again.error, None);
    assert_eq!(again.logs, "blue");
    assert!(!lab.dir.join("note").exists());
    lab.assert_idle();
}

#[test]
fn lifetime_budget_does_not_fail_a_peer_or_leak_capacity() {
    let lab = Lab::new(Limits::pool_default());
    let mut slow = lab.guest("work", COUNTDOWN);
    let budget = 100_000;
    slow.fuel = budget;
    lab.host.create(slow).unwrap();
    lab.host.create(lab.guest("peer", HELLO)).unwrap();
    let reports = lab.host.start(&["work".into(), "peer".into()]).unwrap();
    let work = reports.iter().find(|r| r.name == "work").unwrap();
    assert_eq!(work.error.as_ref().unwrap().code, "E_FUEL");
    assert!((1..=budget).contains(&work.fuel_used));
    let peer = reports.iter().find(|r| r.name == "peer").unwrap();
    assert_eq!(peer.error, None);
    assert_eq!(peer.logs, "Hello, ToyBoxes!\n");
    lab.assert_idle();
}

#[test]
fn admission_errors_do_not_leave_transient_owners() {
    let lab = Lab::new(Limits::default());
    for (wat, code) in [
        (
            r#"(module (memory 1025) (func (export "_start")))"#,
            "E_MEMORY",
        ),
        (
            r#"(module (import "example" "clock" (func)) (func (export "_start")))"#,
            "E_IMPORT",
        ),
    ] {
        let guest = lab.guest("first", wat);
        assert_eq!(lab.host.run(guest).unwrap_err().code, code);
        lab.assert_idle();
        assert!(lab.host.list().unwrap().is_empty());
    }
    let healthy = lab.host.run(lab.guest("first", HELLO)).unwrap();
    assert_eq!(healthy.error, None);
    lab.assert_idle();
}

#[test]
fn cancellation_observes_weighted_turns_and_releases_both_leases() {
    let lab = Lab::new(Limits::pool_default());
    let session = Session::new(Limits::pool_default()).unwrap();
    let mut a = lab.guest("light", COUNTDOWN);
    a.limits.cpu = 200;
    let mut b = a.clone();
    b.name = "heavy".into();
    b.limits.cpu = 400;
    let mut calls = Vec::new();
    let reports = session
        .run(&[a, b], |name, used| {
            calls.push((name.to_owned(), used));
            used > 0
        })
        .unwrap();
    assert_eq!(calls.len(), 4, "two turns per guest: {calls:?}");
    assert_eq!(calls[0], ("light".to_string(), 0));
    assert_eq!(calls[1], ("heavy".to_string(), 0));
    // A pacing delay can change the order of the two cancellation callbacks.
    let first_turn = |name: &str| calls[2..].iter().find(|(n, _)| n == name).unwrap().1;
    // Fuel, not wall time. A metered block may leave a small unused remainder.
    assert!(
        first_turn("heavy") > first_turn("light") * 3 / 2,
        "{calls:?}"
    );
    assert_eq!(reports.len(), 2);
    for report in reports {
        assert_eq!(report.error.unwrap().code, "E_STOPPED");
    }
    let used = session.used();
    assert_eq!((used.memory, used.storage, used.cpu), (0, 0, 0));
}

#[test]
fn denied_capabilities_and_memory_growth_preserve_the_running_guest() {
    let lab = Lab::new(Limits::default());
    let mut spec = lab.guest("bounds", r#"(module
      (import "toyboxes" "env" (func $env (param i32 i32 i32 i32) (result i32)))
      (import "toyboxes" "read" (func $read (param i32 i32 i32 i32) (result i32)))
      (memory (export "memory") 1)
      (data (i32.const 0) "PATH")
      (func (export "_start")
        (if (i32.ne (call $env (i32.const 0) (i32.const 4) (i32.const 0) (i32.const 0)) (i32.const -2)) (then unreachable))
        (if (i32.ne (call $read (i32.const 0) (i32.const 4) (i32.const 0) (i32.const 0)) (i32.const -5)) (then unreachable))
        (if (i32.ne (memory.grow (i32.const 1024)) (i32.const -1)) (then unreachable))
        (if (i32.ne (memory.size) (i32.const 1)) (then unreachable))
        (if (i32.ne (memory.grow (i32.const 1)) (i32.const 1)) (then unreachable))))"#);
    spec.filesystem = false;
    let report = lab.host.run(spec).unwrap();
    assert_eq!(report.error, None);
    lab.assert_idle();
}
