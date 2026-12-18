use super::*;
use std::sync::atomic::{AtomicUsize, Ordering};

const CEILING: usize = 65_536;

fn station() -> Spec {
    Spec {
        name: "station-00".into(),
        entry: std::env::current_dir().unwrap().join("examples/hello.wasm"),
        runtime: Runtime::Wasm,
        limits: Limits {
            memory: 8 << 20,
            storage: 0,
            cpu: 250,
        },
        fuel: 100_000_000,
        env: BTreeMap::from([
            ("LABEL".into(), "水瀬 \"east\"\\west".into()),
            ("WINDOW".into(), "2026-12-17T00:00Z\t12.5\n".into()),
        ]),
        filesystem: false,
    }
}

fn old_len(spec: &Spec) -> usize {
    serde_json::to_vec(spec).unwrap().len()
}

fn sized(name: &str, target: usize, limits: Limits) -> Spec {
    let mut spec = station();
    spec.name = name.into();
    spec.limits = limits;
    for key in ["BLOCK_A", "BLOCK_B", "BLOCK_C"] {
        spec.env.insert(key.into(), String::new());
    }
    let base = old_len(&spec);
    let controls = (target - base) / 6;
    let remainder = (target - base) % 6;
    for (index, key) in ["BLOCK_A", "BLOCK_B", "BLOCK_C"].into_iter().enumerate() {
        let quota = controls.saturating_sub(index * 4096).min(4096);
        spec.env.insert(
            key.into(),
            "\u{1}".repeat(quota)
                + &if index == 2 {
                    "a".repeat(remainder)
                } else {
                    String::new()
                },
        );
    }
    spec.validate().unwrap();
    assert_eq!(old_len(&spec), target);
    spec
}

fn expected_row(spec: Spec) -> Row {
    Row {
        spec,
        state: State::Created,
        transient: false,
        fuel_used: 0,
        error: None,
    }
}

struct Scratch(std::path::PathBuf);
impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-catalog-size-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed),
        ));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }
}
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn original_serializer_agrees_with_count_and_persisted_registration_bytes() {
    let station = station();
    station.validate().unwrap();
    let old = serde_json::to_vec(&station).unwrap();
    let json = std::str::from_utf8(&old).unwrap();
    assert!(json.contains("水瀬"));
    assert!(json.contains(r#"\"east\"\\west"#));
    assert!(json.contains(r"\t12.5\n"));
    assert_eq!(encoded_spec_len(&station).unwrap(), old.len());
    #[cfg(target_os = "linux")]
    {
        let mut fixed = station.clone();
        fixed.entry = "/toyboxes-lab/station-summary.wasm".into();
        fixed.validate().unwrap();
        assert_eq!(old_len(&fixed), 246);
        assert_eq!(encoded_spec_len(&fixed).unwrap(), old_len(&fixed));
        println!(
            "fixed station old temporary encoded Spec bytes: {}",
            old_len(&fixed)
        );
    }

    let scratch = Scratch::new();
    let home = scratch.0.join("pool");
    let manager = Managed::new(home.clone());
    let limits = station.limits;
    manager.init(limits).unwrap();
    let mut expected = Catalog {
        version: VERSION,
        capacity: limits,
        rows: vec![],
    };
    let below = sized("below", CEILING - 1, limits);
    let exact = sized("exact", CEILING, limits);
    let above = sized("above", CEILING + 1, limits);
    for spec in [&below, &exact, &above] {
        assert_eq!(encoded_spec_len(spec).unwrap(), old_len(spec));
    }
    for spec in [station, below, exact] {
        manager.create(spec.clone()).unwrap();
        expected.rows.push(expected_row(spec));
        assert_eq!(
            fs::read(home.join("pool.json")).unwrap(),
            serde_json::to_vec(&expected).unwrap()
        );
    }
    let before = fs::read(home.join("pool.json")).unwrap();
    let names = || {
        fs::read_dir(&home)
            .unwrap()
            .map(|entry| entry.unwrap().file_name())
            .collect::<BTreeSet<_>>()
    };
    let names_before = names();
    let size = manager.create(above).unwrap_err();
    assert_eq!(size.code, "E_SIZE");
    assert_eq!(
        size.message,
        "catalog limit: 64 entries, 64 KiB per encoded spec"
    );
    assert_eq!(fs::read(home.join("pool.json")).unwrap(), before);
    assert_eq!(names(), names_before);
}

#[test]
fn duplicate_full_size_and_pool_gates_preserve_priority_and_rows() {
    let base = station();
    let mut db = Catalog {
        version: VERSION,
        capacity: base.limits,
        rows: vec![],
    };
    db.insert(base.clone(), false).unwrap();
    let mut nonfit = base.limits;
    nonfit.cpu += 1;
    let before = serde_json::to_vec(&db).unwrap();
    for (name, len, expected) in [
        (&*base.name, CEILING + 1, "E_EXISTS"),
        ("above", CEILING + 1, "E_SIZE"),
        ("exact", CEILING, "E_POOL"),
    ] {
        assert_eq!(
            db.insert(sized(name, len, nonfit), false).unwrap_err().code,
            expected
        );
        assert_eq!(serde_json::to_vec(&db).unwrap(), before);
    }
    for index in 1..MAX_ROWS {
        let mut spec = base.clone();
        spec.name = format!("job-{index:02}");
        db.insert(spec, false).unwrap();
    }
    let before = serde_json::to_vec(&db).unwrap();
    assert_eq!(
        db.insert(sized("excess", CEILING, nonfit), false)
            .unwrap_err()
            .code,
        "E_SIZE"
    );
    assert_eq!(db.insert(base, false).unwrap_err().code, "E_EXISTS");
    assert_eq!(serde_json::to_vec(&db).unwrap(), before);
}

#[cfg(unix)]
#[test]
fn serializer_error_matches_old_mapping_unless_earlier_gate_applies() {
    use std::os::unix::ffi::OsStringExt;
    // PathBuf serialization can fail on Unix. This is deliberately exercised
    // only at the private insertion seam, never as a valid public Spec.
    let mut spec = station();
    spec.entry = std::ffi::OsString::from_vec(vec![b'/', 0xff]).into();
    assert!(spec.validate().is_err());
    let old = serde_json::to_vec(&spec)
        .map_err(|_| invalid())
        .unwrap_err();
    let new = encoded_spec_len(&spec).unwrap_err();
    assert_eq!((&new.code, &new.message), (&old.code, &old.message));
    let base = station();
    let mut db = Catalog {
        version: VERSION,
        capacity: base.limits,
        rows: vec![],
    };
    assert_eq!(db.insert(spec.clone(), false).unwrap_err().code, old.code);
    assert!(db.rows.is_empty());
    db.insert(base.clone(), false).unwrap();
    assert_eq!(db.insert(spec.clone(), false).unwrap_err().code, "E_EXISTS");
    for index in 1..MAX_ROWS {
        let mut row = base.clone();
        row.name = format!("job-{index:02}");
        db.insert(row, false).unwrap();
    }
    spec.name = "nonduplicate".into();
    assert_eq!(db.insert(spec, false).unwrap_err().code, "E_SIZE");
    assert_eq!(db.rows.len(), MAX_ROWS);
}

#[test]
fn replacement_reuses_encoded_size_and_pool_gates_at_full_row_count() {
    let base = station();
    let mut db = Catalog {
        version: VERSION,
        capacity: base.limits,
        rows: vec![],
    };
    for index in 0..MAX_ROWS {
        let mut spec = base.clone();
        spec.name = format!("job-{index:02}");
        db.insert(spec, false).unwrap();
    }
    let index = MAX_ROWS / 2;
    let name = db.rows[index].spec.name.clone();
    let mut nonfit = base.limits;
    nonfit.cpu += 1;
    let initial = serde_json::to_vec(&db).unwrap();
    let mut expected = serde_json::from_slice::<Catalog>(&initial).unwrap();
    for size in [CEILING - 1, CEILING] {
        let replacement = sized(&name, size, base.limits);
        expected.rows[index].spec = replacement.clone();
        db.replace_spec(&name, replacement).unwrap();
        assert_eq!(db.rows.len(), MAX_ROWS);
        assert_eq!(
            serde_json::to_vec(&db).unwrap(),
            serde_json::to_vec(&expected).unwrap()
        );
    }
    let before = serde_json::to_vec(&db).unwrap();
    for (size, error) in [(CEILING + 1, "E_SIZE"), (CEILING, "E_POOL")] {
        assert_eq!(
            db.replace_spec(&name, sized(&name, size, nonfit))
                .unwrap_err()
                .code,
            error
        );
        assert_eq!(serde_json::to_vec(&db).unwrap(), before);
    }
}
