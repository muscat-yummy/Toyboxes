//! Logical admission accounting and private, ephemeral guest files.
use crate::api::GuestSettings;
use crate::{Error, Limits, Result, Runtime, Spec};

use std::sync::{Arc, Mutex};

pub const LOG_CAP: usize = 64 * 1024;
pub const TRANSFER_CAP: usize = 64 * 1024;
const MAX_FILES: usize = 128;
pub const MAX_PATH_BYTES: usize = 255;
pub(crate) const MAX_RUNNING: usize = 64;

const ZERO: Limits = Limits {
    memory: 0,
    storage: 0,
    cpu: 0,
};

struct Allocation {
    id: u64,
    name: String,
    limits: Limits,
}

struct State {
    used: Limits,
    next_id: u64,
    active: Vec<Allocation>,
}

/// A pool of logical resource units, shared by leases from this pool only.
/// The managed CLI uses a file-locked catalog for cross-process accounting.
pub struct Pool {
    capacity: Limits,
    state: Arc<Mutex<State>>,
}

/// Holds a reservation until it is dropped. A lease is not cloneable.
pub struct Lease {
    id: u64,
    state: Arc<Mutex<State>>,
}

#[cold]
fn pool_ceiling(dimension: &str, ceiling: u64, unit: &str) -> Error {
    Error::new(
        "E_POOL",
        format!("configured logical pool {dimension} ceiling exceeded ({ceiling} {unit})"),
    )
}

fn allocation_failed() -> Error {
    Error::new("E_MEMORY", "host allocation failed")
}

fn copy_string(value: &str) -> Result<String> {
    let mut out = String::new();
    out.try_reserve_exact(value.len())
        .map_err(|_| allocation_failed())?;
    out.push_str(value);
    Ok(out)
}

impl Pool {
    pub fn new(capacity: Limits) -> Result<Self> {
        if capacity.memory == 0 || !(1..=64_000).contains(&capacity.cpu) {
            return Err(invalid(
                "pool memory must be positive; cpu must be 1..=64000 millicores",
            ));
        }
        Ok(Self {
            capacity,
            state: Arc::new(Mutex::new(State {
                used: ZERO,
                next_id: 0,
                active: Vec::new(),
            })),
        })
    }

    /// Atomically checks all dimensions before publishing any reservation.
    pub fn reserve(&self, name: &str, limits: Limits) -> Result<Lease> {
        crate::api::validate_name(name)?;
        if limits.memory == 0 || !(1..=1000).contains(&limits.cpu) {
            return Err(invalid(
                "reservation memory must be positive; cpu must be 1..=1000 millicores",
            ));
        }
        let mut state = self
            .state
            .lock()
            .map_err(|_| Error::new("E_STATE", "resource pool mutex poisoned"))?;
        if state.active.iter().any(|a| a.name == name) {
            return Err(Error::new("E_BUSY", "sandbox already has a reservation"));
        }
        if state.active.len() == MAX_RUNNING {
            return Err(Error::new(
                "E_POOL",
                format!("logical pool active-job limit reached ({MAX_RUNNING} jobs)"),
            ));
        }
        // Diagnostic order: memory, storage, then CPU. Treat sum overflow as
        // exceeding that configured dimension and publish nothing on failure.
        let next = Limits {
            memory: state
                .used
                .memory
                .checked_add(limits.memory)
                .filter(|&used| used <= self.capacity.memory)
                .ok_or_else(|| pool_ceiling("memory", self.capacity.memory, "bytes"))?,
            storage: state
                .used
                .storage
                .checked_add(limits.storage)
                .filter(|&used| used <= self.capacity.storage)
                .ok_or_else(|| pool_ceiling("storage", self.capacity.storage, "bytes"))?,
            cpu: state
                .used
                .cpu
                .checked_add(limits.cpu)
                .filter(|&used| used <= self.capacity.cpu)
                .ok_or_else(|| {
                    let unit = if self.capacity.cpu == 1 {
                        "millicore"
                    } else {
                        "millicores"
                    };
                    pool_ceiling("CPU", u64::from(self.capacity.cpu), unit)
                })?,
        };
        let id = state.next_id;
        let next_id = id
            .checked_add(1)
            .ok_or_else(|| Error::new("E_POOL", "logical pool reservation unavailable"))?;
        let name = copy_string(name)?;
        state
            .active
            .try_reserve(1)
            .map_err(|_| allocation_failed())?;
        state.active.push(Allocation { id, name, limits });
        state.used = next;
        state.next_id = next_id;
        Ok(Lease {
            id,
            state: Arc::clone(&self.state),
        })
    }

    /// Sum of current reservations; this is not measured process usage.
    pub fn used(&self) -> Limits {
        self.state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .used
    }
}

impl Drop for Lease {
    fn drop(&mut self) {
        let mut state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if let Some(i) = state.active.iter().position(|a| a.id == self.id) {
            let a = state.active.swap_remove(i);
            state.used.memory -= a.limits.memory;
            state.used.storage -= a.limits.storage;
            state.used.cpu -= a.limits.cpu;
        }
    }
}

struct File {
    path: String,
    data: Vec<u8>,
}

/// An isolated, in-memory regular-file store. Never interprets guest paths as
/// host paths, and has no link, directory-handle, mount, or sharing operation.
pub struct Vfs {
    cap: usize,
    used: usize,
    enabled: bool,
    files: Vec<File>,
}

fn quota() -> Error {
    Error::new("E_QUOTA", "private filesystem quota exceeded")
}

fn absent() -> Error {
    Error::new("E_NOT_FOUND", "private file not found")
}

impl Vfs {
    pub fn new(storage: u64, enabled: bool) -> Result<Self> {
        let cap = usize::try_from(storage).map_err(|_| invalid("storage is too large for host"))?;
        Ok(Self {
            cap,
            used: 0,
            enabled,
            files: Vec::new(),
        })
    }

    fn lookup(&self, path: &str) -> Result<Option<usize>> {
        if !self.enabled {
            return Err(Error::new(
                "E_DENIED",
                "private filesystem capability denied",
            ));
        }
        if path.is_empty()
            || path.len() > MAX_PATH_BYTES
            || path
                .chars()
                .any(|c| c.is_control() || c == '\\' || c == ':')
            || path
                .split('/')
                .any(|s| s.is_empty() || s == "." || s == "..")
        {
            return Err(Error::new(
                "E_PATH",
                "expected a canonical relative UTF-8 path",
            ));
        }
        Ok(self.files.iter().position(|f| f.path == path))
    }

    /// Returns a file's bytes without allocating a second buffer.
    pub fn read(&self, path: &str) -> Result<&[u8]> {
        self.lookup(path)?
            .map(|i| self.files[i].data.as_slice())
            .ok_or_else(absent)
    }

    /// Move an explicitly loaded input into a new, unused private store.
    pub(crate) fn seed_inputs(&mut self, data: Vec<u8>, auxiliary: Option<Vec<u8>>) -> Result<()> {
        let path = "input";
        self.lookup(path)?;
        if !self.files.is_empty() || self.used != 0 {
            return Err(Error::new(
                "E_STATE",
                "private input requires an empty filesystem",
            ));
        }
        let extra = auxiliary.as_ref().map_or(0, Vec::len);
        let used = data.len().checked_add(extra).ok_or_else(quota)?;
        if self.cap == 0 || used > TRANSFER_CAP || used > self.cap {
            return Err(quota());
        }
        let path = copy_string(path)?;
        let auxiliary = auxiliary
            .map(|data| -> Result<File> {
                Ok(File {
                    path: copy_string("input2")?,
                    data,
                })
            })
            .transpose()?;
        self.files
            .try_reserve(1 + usize::from(auxiliary.is_some()))
            .map_err(|_| allocation_failed())?;
        self.used = used;
        self.files.push(File { path, data });
        if let Some(file) = auxiliary {
            self.files.push(file);
        }
        Ok(())
    }

    pub(crate) fn take_output(&mut self) -> Result<Vec<u8>> {
        let index = self.lookup("output")?.ok_or_else(absent)?;
        let file = self.files.remove(index);
        self.used -= file.data.len();
        Ok(file.data)
    }

    /// Replaces a whole file only once preflight and allocation succeed.
    pub fn write(&mut self, path: &str, data: &[u8]) -> Result<()> {
        let existing = self.lookup(path)?;
        if data.len() > TRANSFER_CAP || (existing.is_none() && self.files.len() == MAX_FILES) {
            return Err(quota());
        }
        let prior = existing.map_or(0, |i| self.files[i].data.len());
        let next = (self.used - prior)
            .checked_add(data.len())
            .filter(|&n| n <= self.cap)
            .ok_or_else(quota)?;
        // At most one extra transfer buffer coexists with live file data.
        let mut buf = Vec::new();
        buf.try_reserve_exact(data.len())
            .map_err(|_| allocation_failed())?;
        buf.extend_from_slice(data);
        if let Some(i) = existing {
            self.files[i].data = buf;
        } else {
            let path = copy_string(path)?;
            self.files.try_reserve(1).map_err(|_| allocation_failed())?;
            self.files.push(File { path, data: buf });
        }
        self.used = next;
        Ok(())
    }

    /// Removes a file and immediately makes its charged bytes available.
    pub fn remove(&mut self, path: &str) -> Result<()> {
        let i = self.lookup(path)?.ok_or_else(absent)?;
        self.used -= self.files.swap_remove(i).data.len();
        Ok(())
    }

    pub fn used_bytes(&self) -> usize {
        self.used
    }
}

fn invalid(message: &str) -> Error {
    Error::new("E_CONFIG", message)
}

const MIB: usize = 1024 * 1024;
const PAGE: usize = 64 * 1024;
const HOST_ALLOWANCE: usize = 2 * MIB;
const MAX_ENV_ENTRIES: usize = 64;
pub const MAX_ENV_KEY_BYTES: usize = 64;
const MAX_ENV_VALUE_BYTES: usize = 4096;
const MAX_ENV_BYTES: usize = 16 * 1024;

/// Maximum input binary size. Does not bound engine compilation allocations.
pub fn module_cap(_spec: &Spec) -> usize {
    MODULE_CAP
}

pub(crate) const MODULE_CAP: usize = 2 * MIB;

/// Maximum input source size. Plain Wasm has no source capability.
pub fn source_cap(spec: &Spec) -> usize {
    source_cap_for(spec.runtime)
}

pub(crate) fn source_cap_for(runtime: Runtime) -> usize {
    match runtime {
        Runtime::Wasm => 0,
        Runtime::Python => MIB,
    }
}

/// Guest linear-memory byte budget, rounded down to whole WebAssembly pages.
/// This is a modelled envelope, not a process RSS measurement or limit.
pub fn linear_memory_cap(spec: &Spec) -> usize {
    linear_memory_cap_for(spec.settings())
}

pub(crate) fn linear_memory_cap_for(spec: GuestSettings<'_>) -> usize {
    let storage = if spec.filesystem {
        spec.limits.storage
    } else {
        0
    };
    let wasm32 = 1_u64 << 32;
    let remaining = spec
        .limits
        .memory
        .saturating_sub(storage)
        .saturating_sub((HOST_ALLOWANCE + MODULE_CAP + source_cap_for(spec.runtime)) as u64)
        .min(wasm32);
    let n = usize::try_from(remaining).unwrap_or(usize::MAX);
    n / PAGE * PAGE
}

/// Validates isolation-related fields before any guest module/source loads.
pub fn validate(spec: &Spec) -> Result<()> {
    validate_settings(spec.settings())
}

pub(crate) fn validate_settings(spec: GuestSettings<'_>) -> Result<()> {
    if spec.fuel == 0 {
        return Err(invalid("fuel must be positive"));
    }
    if !(1..=1000).contains(&spec.limits.cpu) {
        return Err(invalid("cpu must be 1..=1000 millicores per sandbox"));
    }
    if usize::try_from(spec.limits.memory).is_err() || usize::try_from(spec.limits.storage).is_err()
    {
        return Err(invalid(
            "memory and storage sizes must fit host address width",
        ));
    }
    let min = match spec.runtime {
        Runtime::Wasm => PAGE,
        Runtime::Python => 4 * MIB,
    };
    if linear_memory_cap_for(spec) < min {
        return Err(invalid(match spec.runtime {
            Runtime::Wasm => "memory must cover reservations and at least 64 KiB of linear memory",
            Runtime::Python => {
                "memory must cover reservations and at least 4 MiB of Python linear memory"
            }
        }));
    }
    if spec.env.len() > MAX_ENV_ENTRIES {
        return Err(invalid("at most 64 environment entries are allowed"));
    }
    let mut total = 0;
    for (key, value) in spec.env {
        if key.len() > MAX_ENV_KEY_BYTES
            || !key
                .as_bytes()
                .first()
                .is_some_and(|c| c.is_ascii_alphabetic() || *c == b'_')
            || !key.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_')
        {
            return Err(invalid(
                "environment names must match [A-Za-z_][A-Za-z0-9_]{0,63}",
            ));
        }
        if value.len() > MAX_ENV_VALUE_BYTES || value.contains('\0') {
            return Err(invalid(
                "environment values must be at most 4096 bytes and contain no NUL",
            ));
        }
        total += key.len() + value.len();
        if total > MAX_ENV_BYTES {
            return Err(invalid(
                "combined environment names and values exceed 16 KiB",
            ));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    use std::path::PathBuf;

    fn budget(memory: u64, storage: u64, cpu: u32) -> Limits {
        Limits {
            memory,
            storage,
            cpu,
        }
    }

    #[test]
    fn reserve_checks_each_dimension_without_partial_accounting() {
        let pool = Pool::new(budget(100, 10, 1000)).unwrap();
        let a = pool.reserve("one", budget(60, 3, 600)).unwrap();
        for (b, message) in [
            (
                budget(41, 0, 10),
                "configured logical pool memory ceiling exceeded (100 bytes)",
            ),
            (
                budget(1, 8, 10),
                "configured logical pool storage ceiling exceeded (10 bytes)",
            ),
            (
                budget(1, 0, 401),
                "configured logical pool CPU ceiling exceeded (1000 millicores)",
            ),
            (
                budget(41, 8, 401),
                "configured logical pool memory ceiling exceeded (100 bytes)",
            ),
        ] {
            assert_eq!(
                pool.reserve("two", b).err().unwrap(),
                Error::new("E_POOL", message)
            );
            assert_eq!(pool.used(), budget(60, 3, 600));
        }
        assert_eq!(
            pool.reserve("one", budget(1, 0, 1)).err().unwrap().code,
            "E_BUSY"
        );
        let b = pool.reserve("two", budget(40, 7, 400)).unwrap();
        assert_eq!(pool.used(), budget(100, 10, 1000));
        drop(a);
        assert_eq!(pool.used(), budget(40, 7, 400));
        drop(b);
        assert_eq!(pool.used(), ZERO);
    }

    #[test]
    fn reserve_overflow_is_not_admitted() {
        let pool = Pool::new(budget(u64::MAX, u64::MAX, 1000)).unwrap();
        let _a = pool.reserve("first", budget(1, 1, 1)).unwrap();
        for (b, dimension) in [
            (budget(u64::MAX, 0, 1), "memory"),
            (budget(1, u64::MAX, 1), "storage"),
        ] {
            let error = pool.reserve("second", b).err().unwrap();
            assert_eq!(
                error,
                Error::new(
                    "E_POOL",
                    format!(
                        "configured logical pool {dimension} ceiling exceeded ({} bytes)",
                        u64::MAX
                    ),
                )
            );
            assert_eq!(pool.used(), budget(1, 1, 1));
        }
    }

    #[test]
    fn active_job_ceiling_is_distinct_from_resource_dimensions() {
        let pool = Pool::new(budget(100, 0, 100)).unwrap();
        let mut leases = Vec::new();
        for i in 0..64 {
            leases.push(pool.reserve(&format!("box_{i}"), budget(1, 0, 1)).unwrap());
        }
        assert_eq!(
            pool.reserve("extra", budget(1, 0, 1)).err().unwrap(),
            Error::new("E_POOL", "logical pool active-job limit reached (64 jobs)")
        );
        assert_eq!(
            pool.reserve("box_0", budget(1, 0, 1)).err().unwrap().code,
            "E_BUSY"
        );
        assert_eq!(pool.used(), budget(64, 0, 64));
        drop(leases.pop());
        let extra = pool.reserve("extra", budget(1, 0, 1)).unwrap();
        assert_eq!(pool.used(), budget(64, 0, 64));
        drop(extra);
        drop(leases);
        assert_eq!(pool.used(), ZERO);
    }

    #[test]
    fn exhausted_reservation_ids_do_not_claim_resource_pressure() {
        let pool = Pool::new(budget(100, 0, 100)).unwrap();
        pool.state.lock().unwrap().next_id = u64::MAX;
        assert_eq!(
            pool.reserve("job", budget(1, 0, 1)).err().unwrap(),
            Error::new("E_POOL", "logical pool reservation unavailable")
        );
        assert_eq!(pool.used(), ZERO);
    }

    #[test]
    fn rejected_replacement_keeps_bytes_and_quota() {
        let mut fs = Vfs::new(5, true).unwrap();
        fs.write("greeting.txt", b"abc").unwrap();
        fs.write("second.txt", b"xy").unwrap();
        assert_eq!(
            fs.write("greeting.txt", b"abcd").unwrap_err().code,
            "E_QUOTA"
        );
        assert_eq!(fs.read("greeting.txt").unwrap(), b"abc");
        assert_eq!(fs.used_bytes(), 5);
        fs.remove("second.txt").unwrap();
        fs.write("greeting.txt", b"ABCDE").unwrap();
        assert_eq!(fs.read("greeting.txt").unwrap(), b"ABCDE");
        assert_eq!(fs.used_bytes(), 5);
    }

    #[test]
    fn paths_are_relative_and_each_guest_has_private_files() {
        let mut a = Vfs::new(100, true).unwrap();
        let mut b = Vfs::new(100, true).unwrap();
        a.write("data/あ.txt", b"a").unwrap();
        assert_eq!(b.read("data/あ.txt").unwrap_err().code, "E_NOT_FOUND");
        b.write("data/あ.txt", b"b").unwrap();
        assert_eq!(a.read("data/あ.txt").unwrap(), b"a");
        assert_eq!(b.read("data/あ.txt").unwrap(), b"b");
        for p in [
            "/file",
            "data//file",
            "./file",
            "data/../file",
            "data:a",
            "data\\a",
            "a\x00b",
        ] {
            assert_eq!(a.read(p).unwrap_err().code, "E_PATH");
        }
        let mut off = Vfs::new(100, false).unwrap();
        assert_eq!(off.write("a", b"a").unwrap_err().code, "E_DENIED");
    }

    #[test]
    fn empty_files_count_and_transfer_independent_of_storage() {
        let mut fs = Vfs::new(1 << 20, true).unwrap();
        let bytes = vec![0; TRANSFER_CAP];
        fs.write("limit", &bytes).unwrap();
        assert_eq!(
            fs.write("large", &vec![0; TRANSFER_CAP + 1])
                .unwrap_err()
                .code,
            "E_QUOTA"
        );
        for i in 1..MAX_FILES {
            fs.write(&i.to_string(), b"").unwrap();
        }
        assert_eq!(fs.write("full", b"").unwrap_err().code, "E_QUOTA");
        fs.remove("1").unwrap();
        fs.write("full", b"").unwrap();
    }

    fn spec() -> Spec {
        Spec {
            name: "test".into(),
            entry: PathBuf::from("not-used-by-isolation-unit-test"),
            runtime: Runtime::Wasm,
            limits: Limits::default(),
            fuel: 1,
            env: BTreeMap::new(),
            filesystem: false,
        }
    }

    #[test]
    fn memory_reserves_storage_when_enabled_and_rounds_down() {
        let mut s = spec();
        s.limits.memory = (HOST_ALLOWANCE + module_cap(&s) + PAGE + 42) as u64;
        s.limits.storage = 43;
        validate(&s).unwrap();
        assert_eq!(linear_memory_cap(&s), PAGE);
        s.filesystem = true;
        assert!(validate(&s).is_err());
        s.runtime = Runtime::Python;
        s.limits.memory = (HOST_ALLOWANCE + module_cap(&s) + source_cap(&s) + 4 * MIB + 43) as u64;
        validate(&s).unwrap();
        assert_eq!(linear_memory_cap(&s), 4 * MIB);
        s.limits.memory -= 1;
        assert!(validate(&s).is_err());
    }

    #[test]
    fn environment_is_bounded_and_uses_ordinary_names() {
        let mut s = spec();
        s.env.insert("LANG".into(), "ja_JP.UTF-8".into());
        validate(&s).unwrap();
        s.env.insert("NOT-AN-IDENTIFIER".into(), "x".into());
        assert!(validate(&s).is_err());
        s.env.remove("NOT-AN-IDENTIFIER");
        for i in 0..4 {
            s.env
                .insert(format!("ENTRY_{i}"), "x".repeat(MAX_ENV_VALUE_BYTES));
        }
        assert!(validate(&s).is_err());
    }
}
