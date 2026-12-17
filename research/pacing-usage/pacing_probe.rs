//! Opt-in stock scheduler ledger for the pinned Linux usage experiment.
use crate::{Limits, Managed, Runtime};
use std::{
    cell::RefCell,
    fs::OpenOptions,
    path::PathBuf,
    time::{Duration, Instant},
};

#[derive(Default, serde::Serialize)]
struct Ledger {
    turns: u64,
    yields: u64,
    sleeps: u64,
    turn_ns: u64,
    sleep_ns: u64,
}

thread_local! {
    static LEDGER: RefCell<Option<Ledger>> = const { RefCell::new(None) };
}

fn ns(wall: Duration) -> u64 {
    u64::try_from(wall.as_nanos()).unwrap()
}

pub(super) fn turn(wall: Duration, yielded: bool) {
    LEDGER.with(|cell| {
        if let Some(ledger) = cell.borrow_mut().as_mut() {
            ledger.turns += 1;
            ledger.yields += u64::from(yielded);
            ledger.turn_ns += ns(wall);
        }
    });
}

pub(super) fn sleep_mark() -> Option<Instant> {
    LEDGER.with(|cell| cell.borrow().as_ref().map(|_| Instant::now()))
}

pub(super) fn sleep_finished(mark: Option<Instant>) {
    if let Some(mark) = mark {
        let wall = ns(mark.elapsed());
        LEDGER.with(|cell| {
            let mut cell = cell.borrow_mut();
            let ledger = cell.as_mut().unwrap();
            ledger.sleeps += 1;
            ledger.sleep_ns += wall;
        });
    }
}

#[test]
#[ignore = "exact owned pacing experiment"]
fn stock_pacing_sample() {
    let case = std::env::var("TOYBOXES_PACING_CASE").unwrap();
    let cpu_m: u32 = std::env::var("TOYBOXES_PACING_CPU")
        .unwrap()
        .parse()
        .unwrap();
    assert!(matches!(cpu_m, 250 | 1000));
    let home = PathBuf::from(std::env::var_os("TOYBOXES_PACING_HOME").unwrap());
    assert!(home.is_absolute());
    let (expected_fuel, logs, runtime, memory, lease_name) = match case.as_str() {
        "report" => {
            let path = PathBuf::from(std::env::var_os("TOYBOXES_PYTHON").unwrap());
            assert!(path.is_absolute());
            (
                15_560_953,
                "Above 34 : [37]\n",
                Runtime::Python,
                32 << 20,
                "box-7265706f7274.lease",
            )
        }
        "hello" => {
            assert!(std::env::var_os("TOYBOXES_PYTHON").is_none());
            (
                70,
                "Hello, ToyBoxes!\n",
                Runtime::Wasm,
                8 << 20,
                "box-68656c6c6f.lease",
            )
        }
        _ => panic!("choose report or hello"),
    };
    let limits = Limits {
        memory,
        storage: 32 << 10,
        cpu: cpu_m,
    };
    let managed = Managed::new(home.clone());
    LEDGER.with(|cell| *cell.borrow_mut() = Some(Ledger::default()));
    let reports = managed.start(std::slice::from_ref(&case)).unwrap();
    let ledger = LEDGER.with(|cell| cell.borrow_mut().take().unwrap());

    assert_eq!(reports.len(), 1);
    assert_eq!(reports[0].name, case);
    assert_eq!(reports[0].fuel_used, expected_fuel);
    assert_eq!(reports[0].logs, logs);
    assert!(reports[0].error.is_none());
    // Check committed state before a read API could recover an abandoned owner.
    let bytes = crate::read_capped(&home.join("pool.json"), 1 << 20).unwrap();
    let persisted: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
    let rows = persisted["rows"].as_array().unwrap();
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0]["state"], "succeeded");
    assert_eq!(rows[0]["fuel_used"], expected_fuel);
    assert_eq!(rows[0]["spec"]["name"], case);
    let stats = managed.stats().unwrap();
    assert_eq!(stats.running, 0);
    assert_eq!(
        stats.used,
        Limits {
            memory: 0,
            storage: 0,
            cpu: 0
        }
    );
    assert_eq!(
        stats.capacity,
        Limits {
            memory: 64 << 20,
            storage: 64 << 10,
            cpu: 1000
        }
    );
    let records = managed.list().unwrap();
    assert_eq!(records.len(), 1);
    assert_eq!(records[0].limits, limits);
    assert_eq!(records[0].runtime, runtime);
    assert_eq!(managed.logs(&case).unwrap(), logs);
    let lease = OpenOptions::new()
        .read(true)
        .write(true)
        .open(home.join(lease_name))
        .unwrap();
    lease.try_lock().expect("settled lease must be available");
    assert_eq!(ledger.turns, ledger.yields + 1);
    if case == "hello" {
        assert_eq!(
            (ledger.turns, ledger.yields, ledger.sleeps, ledger.sleep_ns),
            (1, 0, 0, 0)
        );
    }

    let mut receipt = serde_json::to_value(ledger).unwrap();
    receipt["case"] = case.into();
    receipt["cpu_m"] = cpu_m.into();
    receipt["reports"] = serde_json::to_value(reports).unwrap();
    receipt["released"] = true.into();
    println!("TOYBOXES_PACING {receipt}");
}
