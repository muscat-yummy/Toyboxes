use super::*;
use std::cell::Cell;
use std::fs::TryLockError;
use std::sync::atomic::{AtomicUsize, Ordering};

struct Home(Managed);
impl Home {
    fn new() -> Self {
        Self::with_capacity(demo().limits)
    }

    fn with_capacity(limits: Limits) -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "toyboxes-lease-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).unwrap();
        let manager = Managed::new(path.join("pool"));
        manager.init(limits).unwrap();
        Self(manager)
    }
}
impl Drop for Home {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(self.0.home.parent().unwrap());
    }
}
fn demo() -> Spec {
    config::load(std::path::Path::new("examples/hello.toybox")).unwrap()
}

#[test]
fn managed_and_one_shot_launches_cannot_double_spend() {
    let home = Home::new();
    let m = &home.0;
    let spec = demo();
    m.create(spec.clone()).unwrap();
    let owner = m
        .transaction(true, |db| m.admit(db, std::slice::from_ref(&spec.name)))
        .unwrap();
    assert_eq!(m.stats().unwrap().used, spec.limits);
    assert_eq!(m.run(spec.clone()).unwrap_err().code, "E_POOL");
    assert_eq!(m.remove(&spec.name).unwrap_err().code, "E_BUSY");
    // An owner exiting without a result releases its kernel-managed handle.
    drop(owner);
    assert_eq!(m.list().unwrap()[0].state, "interrupted");
    assert_eq!(m.stats().unwrap().running, 0);
    assert!(m.run(spec).unwrap().error.is_none());
    assert_eq!(m.list().unwrap().len(), 1);
}

#[test]
fn interrupted_transient_can_recover_even_if_next_command_fails() {
    let home = Home::new();
    let m = &home.0;
    let mut spec = demo();
    spec.name = "transient_0".into();
    let owner = m
        .transaction(true, |db| {
            db.insert(spec.clone(), true)?;
            m.admit(db, std::slice::from_ref(&spec.name))
        })
        .unwrap();
    drop(owner);
    // This reads the orphaned reservation, then aborts without committing.
    assert_eq!(m.stop("missing").unwrap_err().code, "E_NOT_FOUND");
    assert_eq!(m.stats().unwrap().running, 0);
    assert!(m.list().unwrap().is_empty());
    assert!(m.run(spec).unwrap().error.is_none());
}

#[test]
fn invalid_catalog_is_not_a_standalone_execution_request() {
    let home = Home::new();
    let m = &home.0;
    fs::write(m.home.join("pool.json"), b"{}").unwrap();
    assert_eq!(m.run(demo()).unwrap_err().code, "E_STATE");
}

#[test]
fn session_refunds_rejected_batch_before_retry() {
    let pool = Session::new(Limits::pool_default()).unwrap();
    let good = demo();
    let mut bad = demo();
    bad.name = "missing".into();
    bad.entry.set_extension("not-found");
    assert!(pool.run(&[good.clone(), bad], |_, _| false).is_err());
    assert_eq!(pool.used().memory, 0);
    let done = pool.run(&[good], |_, _| false).unwrap();
    assert_eq!(done[0].logs, "Hello, ToyBoxes!\n");
    assert_eq!(pool.used().memory, 0);
}

#[test]
fn init_does_not_replace_files_in_an_existing_directory() {
    let home = Home::new();
    let parent = home.0.home.parent().unwrap();
    let other = Managed::new(parent.to_owned());
    let unrelated = parent.join("pool.pending");
    fs::write(&unrelated, b"unrelated").unwrap();
    assert!(other.init(Limits::pool_default()).is_err());
    assert_eq!(fs::read(unrelated).unwrap(), b"unrelated");
}

fn pair_cap(limits: Limits) -> Limits {
    Limits {
        cpu: 2 * limits.cpu,
        memory: 2 * limits.memory,
        storage: 2 * limits.storage,
    }
}

fn register_pair(m: &Managed, east_entry: Option<PathBuf>) -> [String; 2] {
    let mut west = demo();
    west.name = "west".into();
    let mut east = west.clone();
    east.name = "east".into();
    if let Some(entry) = east_entry {
        east.entry = entry;
    }
    let names = [west.name.clone(), east.name.clone()];
    m.create(west).unwrap();
    m.create(east).unwrap();
    names
}

fn record(m: &Managed, name: &str) -> Record {
    m.list()
        .unwrap()
        .into_iter()
        .find(|row| row.name == name)
        .expect("registered row")
}

fn lease_file(m: &Managed, name: &str) -> File {
    File::options()
        .read(true)
        .write(true)
        .open(m.sidecar(name, "lease"))
        .expect("registered lease file")
}

#[test]
fn one_failed_completion_does_not_erase_committed_peer_or_release_its_own_lease() {
    let one = demo().limits;
    let home = Home::with_capacity(pair_cap(one));
    let m = &home.0;
    let names = register_pair(m, None);
    let mut batch = m.transaction(true, |db| m.admit(db, &names)).unwrap();
    let [west, east] = names.clone().map(|name| Report {
        logs: format!("{name} finished\n"),
        name,
        fuel_used: 70,
        error: None,
    });

    // A trusted test fault models one local finalization operation failing
    // before it can change the row. Both reports belong to this same owner.
    let error = m
        .finish_round_with(&[west, east], &mut batch.locks, |db, report| {
            if report.name == "west" {
                return Err(Error::new("E_IO", "synthetic row finalization failure"));
            }
            m.finish(db, report)
        })
        .unwrap_err();
    assert_eq!(error.code, "E_IO");

    let restored: Catalog =
        serde_json::from_slice(&fs::read(m.home.join("pool.json")).unwrap()).unwrap();
    assert_eq!(restored.get("east").unwrap().state.label(), "succeeded");
    assert_eq!(restored.get("east").unwrap().fuel_used, 70);
    assert_eq!(restored.get("west").unwrap().state.label(), "running");
    assert_eq!(m.logs("east").unwrap(), "east finished\n");
    assert_eq!(m.logs("west").unwrap(), "");
    assert_eq!(m.stats().unwrap().used, one);
    assert!(matches!(
        lease_file(m, "west").try_lock(),
        Err(TryLockError::WouldBlock)
    ));
    assert!(lease_file(m, "east").try_lock().is_ok());

    // Dropping this owned handle models an owner exit; no live process is signalled.
    drop(batch);
    let recovered = record(m, "west");
    assert_eq!(recovered.state, "interrupted");
    assert_eq!(recovered.error.unwrap().code, "E_INTERRUPTED");
    assert_eq!(m.stats().unwrap().running, 0);
    assert_eq!(record(m, "east").state, "succeeded");
    assert_eq!(m.logs("east").unwrap(), "east finished\n");
}

#[test]
fn transaction_callback_runs_only_after_persisted_commit() {
    let home = Home::new();
    let m = &home.0;
    let path = m.home.join("pool.json");
    let before = fs::read(&path).unwrap();
    let callbacks = Cell::new(0);

    let error = m
        .transaction_after(
            true,
            |db| {
                db.insert(demo(), false)?;
                Err::<(), _>(Error::new("E_IO", "synthetic operation failure"))
            },
            |_| callbacks.set(callbacks.get() + 1),
        )
        .unwrap_err();
    assert_eq!(error.code, "E_IO");
    assert_eq!(callbacks.get(), 0);
    assert_eq!(fs::read(&path).unwrap(), before);

    // A directory at the owned temporary path makes the atomic write fail.
    let pending = m.home.join("pool.pending");
    fs::create_dir(&pending).unwrap();
    let error = m
        .transaction_after(
            true,
            |db| db.insert(demo(), false),
            |_| callbacks.set(callbacks.get() + 1),
        )
        .unwrap_err();
    assert_eq!(error.code, "E_IO");
    assert_eq!(callbacks.get(), 0);
    assert_eq!(fs::read(&path).unwrap(), before);
    fs::remove_dir(&pending).unwrap();

    m.transaction_after(
        true,
        |db| db.insert(demo(), false),
        |_| {
            let saved: Catalog = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
            assert_eq!(saved.get("hello").unwrap().state.label(), "created");
            // A separately opened handle cannot acquire the catalog guard
            // even though the new bytes are already visible on disk.
            let other_guard = File::options()
                .read(true)
                .write(true)
                .open(m.home.join("pool.lock"))
                .unwrap();
            assert!(matches!(
                other_guard.try_lock(),
                Err(TryLockError::WouldBlock)
            ));
            callbacks.set(callbacks.get() + 1);
        },
    )
    .unwrap();
    assert_eq!(callbacks.get(), 1);
}

#[test]
fn stop_after_admission_before_prepare_spends_no_fuel_and_leaves_peer_unaffected() {
    let home = Home::with_capacity(pair_cap(demo().limits));
    let m = &home.0;
    let [west, east] = register_pair(m, None);
    let batch = m
        .transaction(true, |db| m.admit(db, &[west.clone(), east.clone()]))
        .unwrap();
    m.stop(&west).unwrap();
    assert_eq!(record(m, &west).state, "stopping");
    assert_eq!(m.stats().unwrap().running, 2);

    let reports = m.execute(batch).unwrap();
    let stopped = reports.iter().find(|report| report.name == west).unwrap();
    assert_eq!(stopped.error.as_ref().unwrap().code, "E_STOPPED");
    assert_eq!(stopped.fuel_used, 0);
    assert!(stopped.logs.is_empty());
    let peer = reports.iter().find(|report| report.name == east).unwrap();
    assert!(peer.error.is_none());
    assert_eq!(peer.logs, "Hello, ToyBoxes!\n");
    assert_eq!(m.stats().unwrap().running, 0);
    assert_eq!(record(m, &west).state, "stopped");
    assert_eq!(record(m, &east).state, "succeeded");
    let retry = m.start(&[west]).unwrap();
    assert!(retry[0].error.is_none());
    assert_eq!(retry[0].logs, peer.logs);
    assert_eq!(retry[0].fuel_used, peer.fuel_used);
}

#[test]
fn pending_stop_does_not_relax_batch_input_validation() {
    let home = Home::with_capacity(pair_cap(demo().limits));
    let m = &home.0;
    let missing = m.home.parent().unwrap().join("later.wasm");
    let names = register_pair(m, Some(missing.clone()));
    let batch = m.transaction(true, |db| m.admit(db, &names)).unwrap();
    m.stop(&names[0]).unwrap();
    assert_eq!(m.execute(batch).unwrap_err().code, "E_IO");
    for name in &names {
        let row = record(m, name);
        assert_eq!(row.state, "failed");
        assert_eq!(row.error.unwrap().code, "E_IO");
        assert_eq!(row.fuel_used, 0);
        assert!(m.logs(name).unwrap().is_empty());
    }
    assert_eq!(m.stats().unwrap().running, 0);

    fs::copy(demo().entry, missing).unwrap();
    let retried = m.start(&names).unwrap();
    assert_eq!(retried.len(), 2);
    for report in &retried {
        assert!(report.error.is_none());
        assert_eq!(report.logs, "Hello, ToyBoxes!\n");
    }
    assert_eq!(retried[0].fuel_used, retried[1].fuel_used);
    assert_eq!(m.stats().unwrap().running, 0);
}

#[test]
fn failed_round_commit_keeps_each_execution_lease_until_owner_exits() {
    let capacity = pair_cap(demo().limits);
    let home = Home::with_capacity(capacity);
    let m = &home.0;
    let names = register_pair(m, None);
    let mut batch = m.transaction(true, |db| m.admit(db, &names)).unwrap();
    let reports = names.clone().map(|name| Report {
        name,
        logs: "new uncommitted log\n".into(),
        fuel_used: 70,
        error: None,
    });
    let pending = m.home.join("pool.pending");
    fs::create_dir(&pending).unwrap();
    let error = m
        .finish_round_with(&reports, &mut batch.locks, |db, report| {
            m.finish(db, report)
        })
        .unwrap_err();
    assert_eq!(error.code, "E_IO");
    assert_eq!(m.stats().unwrap().used, capacity);
    for name in &names {
        assert_eq!(record(m, name).state, "running");
        assert!(m.logs(name).unwrap().is_empty());
        assert!(matches!(
            lease_file(m, name).try_lock(),
            Err(TryLockError::WouldBlock)
        ));
    }
    fs::remove_dir(&pending).unwrap();
    drop(batch);
    assert_eq!(m.stats().unwrap().running, 0);
    for name in &names {
        let recovered = record(m, name);
        assert_eq!(recovered.state, "interrupted");
        assert_eq!(recovered.error.unwrap().code, "E_INTERRUPTED");
        assert!(m.logs(name).unwrap().is_empty());
    }
}

fn admitted_pair_with_missing_entry(m: &Managed) -> (Batch, [String; 2], Error) {
    let removed = m.home.parent().unwrap().join("owned-entry.wasm");
    fs::copy(demo().entry, &removed).unwrap();
    let names = register_pair(m, Some(removed.clone()));
    let batch = m.transaction(true, |db| m.admit(db, &names)).unwrap();
    fs::remove_file(removed).unwrap();
    // The first entry is still valid. Preparing the batch does not run
    // either guest before the second entry fails to load.
    let Err(error) = machines(&batch.specs) else {
        panic!("expected preparation to fail after an entry was removed");
    };
    assert_eq!(error.code, "E_IO");
    (batch, names, error)
}

#[test]
fn settled_load_failure_releases_leases_before_the_batch_owner_is_dropped() {
    let capacity = pair_cap(demo().limits);
    let home = Home::with_capacity(capacity);
    let m = &home.0;
    let (mut batch, names, error) = admitted_pair_with_missing_entry(m);
    assert_eq!(m.stats().unwrap().used, capacity);
    for name in &names {
        assert!(matches!(
            lease_file(m, name).try_lock(),
            Err(TryLockError::WouldBlock)
        ));
    }

    m.finish_load_failure(&mut batch, &error).unwrap();

    let saved: Catalog =
        serde_json::from_slice(&fs::read(m.home.join("pool.json")).unwrap()).unwrap();
    assert_eq!(saved.stats().unwrap().running, 0);
    assert_eq!(
        saved.stats().unwrap().used,
        Limits {
            memory: 0,
            storage: 0,
            cpu: 0,
        }
    );
    // The owner is intentionally still in scope. Observe the committed rows
    // and check independent OS locks, not just the catalog's counters.
    for name in &names {
        let row = saved.get(name).unwrap();
        assert_eq!(row.state.label(), "failed");
        assert_eq!(row.fuel_used, 0);
        assert_eq!(row.error.as_ref(), Some(&error));
        assert!(lease_file(m, name).try_lock().is_ok());
        assert!(m.logs(name).unwrap().is_empty());
    }
    assert!(batch.locks.is_empty());
}

#[test]
fn load_failure_commit_error_keeps_leases_until_owner_drop_and_recovery() {
    let capacity = pair_cap(demo().limits);
    let home = Home::with_capacity(capacity);
    let m = &home.0;
    let (mut batch, names, load_error) = admitted_pair_with_missing_entry(m);
    let path = m.home.join("pool.json");
    let original = fs::read(&path).unwrap();
    let pending = m.home.join("pool.pending");
    // A directory in the private atomic-write slot forces local commit I/O
    // failure; the catalog cannot persist any of the terminal rows.
    fs::create_dir(&pending).unwrap();
    let commit_error = m.finish_load_failure(&mut batch, &load_error).unwrap_err();
    assert_eq!(commit_error.code, "E_IO");
    assert_eq!(fs::read(&path).unwrap(), original);
    assert_eq!(m.stats().unwrap().used, capacity);
    assert_eq!(batch.locks.len(), names.len());
    for name in &names {
        let row = record(m, name);
        assert_eq!(row.state, "running");
        assert_eq!(row.fuel_used, 0);
        assert!(row.error.is_none());
        assert!(m.logs(name).unwrap().is_empty());
        assert!(matches!(
            lease_file(m, name).try_lock(),
            Err(TryLockError::WouldBlock)
        ));
    }

    fs::remove_dir(pending).unwrap();
    drop(batch);
    // Cooperating clients recover the still-active catalog after owner exit.
    assert_eq!(m.stats().unwrap().running, 0);
    for name in &names {
        let row = record(m, name);
        assert_eq!(row.state, "interrupted");
        assert_eq!(row.fuel_used, 0);
        assert_eq!(row.error.unwrap().code, "E_INTERRUPTED");
        assert!(m.logs(name).unwrap().is_empty());
        assert!(lease_file(m, name).try_lock().is_ok());
    }
}
