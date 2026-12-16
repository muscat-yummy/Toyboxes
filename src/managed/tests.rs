use super::*;
use std::sync::atomic::{AtomicUsize, Ordering};

struct Home(Managed);
impl Home {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "toyboxes-lease-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).unwrap();
        let manager = Managed::new(path.join("pool"));
        manager.init(demo().limits).unwrap();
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
