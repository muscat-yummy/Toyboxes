//! Exercise actual foreground CLI ownership, accounting and process exit.
//! No provider account, network, root or host resource controller required.
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};
use toyboxes::{Limits, Managed, config};

struct Fixture {
    dir: PathBuf,
    owner: Child,
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = self.owner.kill();
        let _ = self.owner.wait();
        let _ = fs::remove_dir_all(&self.dir);
    }
}

fn launch(dir: &Path) -> Child {
    Command::new(env!("CARGO_BIN_EXE_toyboxes"))
        .args(["start", "west", "east", "--json"])
        .env("TOYBOXES_HOME", dir)
        .stdout(Stdio::null())
        .spawn()
        .unwrap()
}

fn wait_for(owner: &mut Child, host: &Managed, count: usize) {
    let deadline = Instant::now() + Duration::from_secs(10);
    while host.stats().unwrap().running != count {
        assert!(owner.try_wait().unwrap().is_none(), "owner exited early");
        assert!(Instant::now() < deadline, "batch state did not settle");
        std::thread::sleep(Duration::from_millis(10));
    }
}

#[test]
fn stop_peer_then_recover_after_owner_exit() {
    assert_eq!(
        wat::parse_str(include_str!("../examples/hosting/counter.wat")).unwrap(),
        include_bytes!("../examples/hosting/counter.wasm")
    );
    let dir = std::env::temp_dir().join(format!("toyboxes-hosting-{}", std::process::id()));
    let host = Managed::new(dir.clone());
    let capacity = Limits {
        cpu: 2,
        memory: 16 << 20,
        storage: 0,
    };
    host.init(capacity).unwrap();
    for name in ["west", "east"] {
        let manifest = format!("examples/hosting/{name}.toybox");
        host.create(config::load(Path::new(&manifest)).unwrap())
            .unwrap();
    }
    let mut test = Fixture {
        owner: launch(&dir),
        dir,
    };
    wait_for(&mut test.owner, &host, 2);
    assert_eq!(host.stats().unwrap().used, capacity);
    assert_eq!(host.start(&["west".into()]).unwrap_err().code, "E_BUSY");
    let mut replacement = config::load(Path::new("examples/hosting/west.toybox")).unwrap();
    replacement.fuel -= 1;
    let catalog = test.dir.join("pool.json");
    let before = fs::read(&catalog).unwrap();
    assert_eq!(host.update("west", replacement).unwrap_err().code, "E_BUSY");
    assert_eq!(fs::read(&catalog).unwrap(), before);
    let mut larger = capacity;
    larger.memory *= 2;
    assert_eq!(host.resize(larger).unwrap_err().code, "E_BUSY");
    assert_eq!(fs::read(catalog).unwrap(), before);
    host.stop("west").unwrap();
    wait_for(&mut test.owner, &host, 1);
    assert_eq!(
        host.stats().unwrap().used,
        Limits {
            cpu: 1,
            memory: 8 << 20,
            storage: 0
        }
    );
    let records = host.list().unwrap();
    assert!(
        records
            .iter()
            .any(|r| r.name == "east" && r.state == "running")
    );
    assert!(
        records
            .iter()
            .any(|r| r.name == "west" && r.state == "stopped")
    );
    // Model abrupt termination of our own local test child, then restart
    // the intended pair. Do not send any command to a hosting provider.
    test.owner.kill().unwrap();
    test.owner.wait().unwrap();
    assert_eq!(host.stats().unwrap().running, 0);
    assert!(
        host.list()
            .unwrap()
            .iter()
            .any(|r| r.name == "east" && r.state == "interrupted")
    );
    test.owner = launch(&test.dir);
    wait_for(&mut test.owner, &host, 2);
    assert_eq!(host.stats().unwrap().used, capacity);
}
