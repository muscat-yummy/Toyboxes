//! State files are operator-owned, not mounted in any guest. Lock a stable
//! sidecar rather than the JSON file, which is replaced on every commit.
use super::*;
use crate::isolation::Pool;
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;
use std::fs::{File, OpenOptions, TryLockError};
use std::io::{self, Write};
use std::path::Path;
use std::time::{Duration, Instant};

#[cfg(test)]
#[path = "catalog_size_tests.rs"]
mod size_tests;

const VERSION: u16 = 1;
const MAX_CATALOG: usize = 6 << 20;
pub(super) const MAX_ROWS: usize = 64;
pub(super) const MAX_LOG: usize = 3 * crate::isolation::LOG_CAP;

#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub(super) enum State {
    Created,
    Running,
    Succeeded,
    Failed,
    Stopped,
    Interrupted,
}
impl State {
    pub(super) fn label(&self) -> &'static str {
        match self {
            Self::Created => "created",
            Self::Running => "running",
            Self::Succeeded => "succeeded",
            Self::Failed => "failed",
            Self::Stopped => "stopped",
            Self::Interrupted => "interrupted",
        }
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Row {
    pub spec: Spec,
    pub state: State,
    pub transient: bool,
    pub fuel_used: u64,
    pub error: Option<Error>,
}
impl Row {
    pub fn active(&self) -> bool {
        self.state == State::Running
    }
}

fn invalid() -> Error {
    Error::new("E_STATE", "invalid or unsupported pool state")
}
#[derive(Default)]
struct EncodedSize(usize);

impl Write for EncodedSize {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.0 = self.0.saturating_add(bytes.len());
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

fn encoded_spec_len(spec: &Spec) -> Result<usize> {
    // Count the complete compact encoding without retaining the bytes.
    let mut size = EncodedSize::default();
    serde_json::to_writer(&mut size, spec).map_err(|_| invalid())?;
    Ok(size.0)
}

fn registration_size() -> Error {
    Error::new(
        "E_SIZE",
        "catalog limit: 64 entries, 64 KiB per encoded spec",
    )
}

pub(super) fn missing() -> Error {
    Error::new("E_NOT_FOUND", "unknown sandbox")
}
pub(super) fn busy() -> Error {
    Error::new("E_BUSY", "sandbox is running or the pool is busy")
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Catalog {
    version: u16,
    pub capacity: Limits,
    pub rows: Vec<Row>,
}

impl Catalog {
    pub fn get(&self, name: &str) -> Result<&Row> {
        validate_name(name)?;
        self.rows
            .iter()
            .find(|r| r.spec.name == name)
            .ok_or_else(missing)
    }
    pub fn get_mut(&mut self, name: &str) -> Result<&mut Row> {
        self.rows
            .iter_mut()
            .find(|r| r.spec.name == name)
            .ok_or_else(missing)
    }
    pub fn insert(&mut self, spec: Spec, transient: bool) -> Result<()> {
        if self.rows.iter().any(|r| r.spec.name == spec.name) {
            return Err(Error::new("E_EXISTS", "sandbox name already registered"));
        }
        if self.rows.len() >= MAX_ROWS {
            return Err(registration_size());
        }
        self.validate_registration(&spec)?;
        self.rows.push(Row {
            spec,
            transient,
            state: State::Created,
            fuel_used: 0,
            error: None,
        });
        Ok(())
    }
    pub(super) fn replace_spec(&mut self, name: &str, spec: Spec) -> Result<()> {
        let row = self.get(name)?;
        if row.active() || row.transient {
            return Err(busy());
        }
        self.validate_registration(&spec)?;
        self.get_mut(name)?.spec = spec;
        Ok(())
    }

    fn validate_registration(&self, spec: &Spec) -> Result<()> {
        if encoded_spec_len(spec)? > 65536 {
            return Err(registration_size());
        }
        // Registration need not fit alongside active peers, but its limits
        // must be admissible when the pool is empty.
        Pool::new(self.capacity)?.reserve(&spec.name, spec.limits)?;
        Ok(())
    }

    /// Recompute allocations under the short global lock. A durable row and
    /// an exclusive execution lock represent the reservation outside it.
    pub fn stats(&self) -> Result<Stats> {
        let pool = Pool::new(self.capacity)?;
        let leases = self
            .rows
            .iter()
            .filter(|r| r.active())
            .map(|r| pool.reserve(&r.spec.name, r.spec.limits))
            .collect::<Result<Vec<_>>>()?;
        Ok(Stats {
            capacity: self.capacity,
            used: pool.used(),
            running: leases.len(),
        })
    }
}

// All filenames are derived internally. Hex avoids Windows device names
// and conflating distinct sandbox names on case-insensitive filesystems.
pub(super) fn key(name: &str) -> String {
    name.as_bytes()
        .iter()
        .fold(String::from("box-"), |mut s, b| {
            use std::fmt::Write;
            write!(&mut s, "{b:02x}").expect("writing into String");
            s
        })
}
pub(super) fn discard(path: &Path) -> Result<()> {
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.into()),
    }
}
fn lock(path: &Path, create: bool) -> Result<Option<File>> {
    match fs::symlink_metadata(path) {
        Ok(m) if !m.is_file() => return Err(invalid()),
        Err(e) if !create || e.kind() != io::ErrorKind::NotFound => return Err(e.into()),
        _ => {}
    }
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(create)
        .truncate(false)
        .open(path)?;
    match file.try_lock() {
        Ok(()) => Ok(Some(file)),
        Err(TryLockError::WouldBlock) => Ok(None),
        Err(TryLockError::Error(e)) => Err(e.into()),
    }
}
pub(super) fn write_atomic(path: &Path, content: &[u8]) -> Result<()> {
    // Caller holds the catalog lock. A stale temp file may be left by a crash.
    let temp = path.with_extension("pending");
    discard(&temp)?;
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(&temp)?;
    file.write_all(content)?;
    file.sync_all()?;
    drop(file);
    fs::rename(temp, path)?;
    Ok(())
}

impl Managed {
    /// Inspect metadata for an operator-selected, trusted local pool.
    ///
    /// This does not open the catalog or sidecars, lock anything, inspect
    /// registered jobs, recover leases, or certify that the pool is usable.
    pub fn doctor_pool_status(&self) -> &'static str {
        let home = match fs::symlink_metadata(&self.home) {
            Ok(home) => home,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return "absent",
            Err(_) => return "unusable",
        };
        if !home.is_dir() {
            return "unusable";
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if home.permissions().mode() & 0o022 != 0 {
                return "unusable";
            }
        }
        match fs::symlink_metadata(self.home.join("pool.json")) {
            Ok(catalog)
                if catalog.is_file()
                    && catalog.len() > 0
                    && catalog.len() <= MAX_CATALOG as u64 =>
            {
                "present_unverified"
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => "absent",
            _ => "unusable",
        }
    }

    fn guard(&self, initializing: bool) -> Result<File> {
        let metadata = fs::symlink_metadata(&self.home).map_err(|e| {
            if e.kind() == io::ErrorKind::NotFound {
                Error::new("E_NOT_FOUND", "pool missing; run toyboxes init")
            } else {
                e.into()
            }
        })?;
        if !metadata.is_dir() {
            return Err(invalid());
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if metadata.permissions().mode() & 0o022 != 0 {
                return Err(Error::new(
                    "E_STATE",
                    "pool directory is writable by group or others",
                ));
            }
        }
        if initializing {
            for entry in fs::read_dir(&self.home)? {
                let name = entry?.file_name();
                if name != "pool.lock" && name != "pool.json" {
                    return Err(Error::new(
                        "E_EXISTS",
                        "pool needs a new or empty dedicated directory",
                    ));
                }
            }
        }
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            if let Some(file) = lock(&self.home.join("pool.lock"), initializing)? {
                return Ok(file);
            }
            if Instant::now() >= deadline {
                return Err(busy());
            }
            std::thread::sleep(Duration::from_millis(10));
        }
    }
    pub(super) fn sidecar(&self, name: &str, kind: &str) -> PathBuf {
        self.home.join(key(name)).with_extension(kind)
    }
    fn commit(&self, db: &Catalog) -> Result<()> {
        let bytes = serde_json::to_vec(db).map_err(|_| invalid())?;
        if bytes.len() > MAX_CATALOG {
            return Err(invalid());
        }
        write_atomic(&self.home.join("pool.json"), &bytes)
    }
    /// Create a local pool once. Never overwrite existing limits or registrations.
    pub fn init(&self, capacity: Limits) -> Result<()> {
        Pool::new(capacity)?;
        let mut builder = fs::DirBuilder::new();
        builder.recursive(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        builder.create(&self.home)?;
        let _guard = self.guard(true)?;
        let state = self.home.join("pool.json");
        match fs::symlink_metadata(&state) {
            Ok(_) => return Err(Error::new("E_EXISTS", "pool already initialized")),
            Err(e) if e.kind() != io::ErrorKind::NotFound => return Err(e.into()),
            _ => {}
        }
        self.commit(&Catalog {
            version: VERSION,
            capacity,
            rows: Vec::new(),
        })
    }

    pub(super) fn acquire(&self, name: &str) -> Result<File> {
        let lease = lock(&self.sidecar(name, "lease"), true)?.ok_or_else(busy)?;
        discard(&self.sidecar(name, "stop"))?;
        Ok(lease)
    }
    /// Change the capacity of an initialized idle pool, preserving its registrations.
    /// Each registration must still fit the proposed empty pool.
    pub fn resize(&self, new_capacity: Limits) -> Result<()> {
        let proposed = Pool::new(new_capacity)?;
        self.transaction(true, |db| {
            if db.rows.iter().any(|row| row.active() || row.transient) {
                return Err(busy());
            }
            for row in &db.rows {
                drop(proposed.reserve(&row.spec.name, row.spec.limits)?);
            }
            db.capacity = new_capacity;
            Ok(())
        })
    }

    /// Serialize cooperating clients only. Drop the lock before compilation,
    /// metered guest code, sleeping, or waiting for a restart.
    pub(super) fn transaction<T>(
        &self,
        write: bool,
        op: impl FnOnce(&mut Catalog) -> Result<T>,
    ) -> Result<T> {
        self.transaction_after(write, op, |_| {})
    }

    /// Like `transaction`, with an immediate callback after a successful
    /// catalog commit. The guard is still held, and a later sidecar cleanup
    /// error does not undo the commit or callback. The callback must not
    /// reenter this pool or perform blocking work.
    pub(super) fn transaction_after<T>(
        &self,
        write: bool,
        op: impl FnOnce(&mut Catalog) -> Result<T>,
        after_commit: impl FnOnce(&T),
    ) -> Result<T> {
        let _guard = self.guard(false)?;
        let bytes = read_capped(&self.home.join("pool.json"), MAX_CATALOG)?;
        let mut db: Catalog = serde_json::from_slice(&bytes).map_err(|_| invalid())?;
        if db.version != VERSION || db.rows.len() > MAX_ROWS {
            return Err(invalid());
        }
        let mut names = BTreeSet::new();
        let mut recovered = false;
        let mut transient = BTreeSet::new();
        for row in &mut db.rows {
            row.spec.validate()?;
            let name = &row.spec.name;
            if !names.insert(name.to_owned()) || (row.transient && !row.active()) {
                return Err(invalid());
            }
            if row.transient {
                transient.insert(name.clone());
            }
            if row.active()
                && let Some(file) = lock(&self.sidecar(name, "lease"), false)?
            {
                // Owner exited without committing. A held OS lock, not a PID
                // or heartbeat timeout, distinguishes a live owner.
                drop(file);
                row.state = State::Interrupted;
                row.error = Some(Error::new(
                    "E_INTERRUPTED",
                    "execution owner exited without reporting",
                ));
                recovered = true;
                discard(&self.sidecar(name, "stop"))?;
            }
        }
        db.rows.retain(|r| !r.transient || r.active());
        db.stats()?;
        // Delete sidecars only after the registration change is committed.
        // Otherwise a failed commit could leave a registered job without its log.
        let out = op(&mut db)?;
        if write || recovered {
            self.commit(&db)?;
            after_commit(&out);
            for name in names {
                if !db.rows.iter().any(|r| r.spec.name == name) {
                    // Transient slot names deliberately keep a stable lease file:
                    // a callback may still hold it while aborting a batch.
                    for kind in ["stop", "log"] {
                        discard(&self.sidecar(&name, kind))?;
                    }
                    if !transient.contains(&name) {
                        discard(&self.sidecar(&name, "lease"))?;
                    }
                }
            }
        }
        Ok(out)
    }
}
