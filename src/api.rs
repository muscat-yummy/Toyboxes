use std::collections::BTreeMap;
use std::fmt;
use std::fs::{self, File};
use std::io::{self, Read};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

/// Default lifetime fuel budget, not a time or instruction count.
pub const DEFAULT_FUEL: u64 = 100_000_000;
pub type Result<T> = std::result::Result<T, Error>;

/// Stable code for automation, with human-readable context.
#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Error {
    pub code: String,
    pub message: String,
}
impl Error {
    pub fn new(code: impl Into<String>, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            message: message.into(),
        }
    }
}
impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.code, self.message)
    }
}
impl std::error::Error for Error {}
impl From<io::Error> for Error {
    fn from(e: io::Error) -> Self {
        Self::new("E_IO", e.to_string())
    }
}

/// Bytes for guest memory envelope and private storage, millicores for scheduling.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Limits {
    pub memory: u64,
    pub storage: u64,
    pub cpu: u32,
}
impl Default for Limits {
    fn default() -> Self {
        Self {
            memory: 64 << 20,
            storage: 1 << 20,
            cpu: 250,
        }
    }
}
impl Limits {
    pub fn pool_default() -> Self {
        Self {
            memory: 128 << 20,
            storage: 8 << 20,
            cpu: 1000,
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Runtime {
    Wasm,
    Python,
}

/// Trusted host configuration. Never inherits host environment variables.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Spec {
    pub name: String,
    pub entry: PathBuf,
    pub runtime: Runtime,
    pub limits: Limits,
    pub fuel: u64,
    pub env: BTreeMap<String, String>,
    pub filesystem: bool,
}
/// Trusted, pathless configuration for a caller-supplied ordinary Wasm module.
#[derive(Clone, Debug)]
pub struct WasmJob {
    pub name: String,
    pub limits: Limits,
    pub fuel: u64,
    pub env: BTreeMap<String, String>,
    pub filesystem: bool,
}

impl WasmJob {
    /// Use the default fuel budget with no environment values or private files.
    pub fn new(name: impl Into<String>, limits: Limits) -> Self {
        Self {
            name: name.into(),
            limits,
            fuel: DEFAULT_FUEL,
            env: BTreeMap::new(),
            filesystem: false,
        }
    }

    pub(crate) fn settings(&self) -> GuestSettings<'_> {
        GuestSettings {
            name: &self.name,
            runtime: Runtime::Wasm,
            limits: self.limits,
            fuel: self.fuel,
            env: &self.env,
            filesystem: self.filesystem,
        }
    }

    pub(crate) fn validate(&self) -> Result<()> {
        validate_name(&self.name)?;
        crate::isolation::validate_settings(self.settings())
    }
}

#[derive(Clone, Copy)]
pub(crate) struct GuestSettings<'a> {
    pub(crate) name: &'a String,
    pub(crate) runtime: Runtime,
    pub(crate) limits: Limits,
    pub(crate) fuel: u64,
    pub(crate) env: &'a BTreeMap<String, String>,
    pub(crate) filesystem: bool,
}

pub(crate) fn validate_name(name: &str) -> Result<()> {
    if name.len() > 63
        || !name
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_alphanumeric)
        || !name
            .bytes()
            .all(|x| x.is_ascii_alphanumeric() || x == b'_' || x == b'-')
    {
        return Err(Error::new(
            "E_NAME",
            "name must match [a-zA-Z0-9][a-zA-Z0-9_-]{0,62}",
        ));
    }
    Ok(())
}
impl Spec {
    pub(crate) fn settings(&self) -> GuestSettings<'_> {
        GuestSettings {
            name: &self.name,
            runtime: self.runtime,
            limits: self.limits,
            fuel: self.fuel,
            env: &self.env,
            filesystem: self.filesystem,
        }
    }

    pub fn validate(&self) -> Result<()> {
        validate_name(&self.name)?;
        if !self.entry.is_absolute() || self.entry.to_str().is_none_or(|s| s.len() > 4096) {
            return Err(Error::new(
                "E_CONFIG",
                "expected an absolute UTF-8 entry path up to 4096 bytes",
            ));
        }
        crate::isolation::validate(self)
    }
}

/// Final result of a guest that entered the scheduler. A trap is a report, not a host failure.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Report {
    pub name: String,
    pub fuel_used: u64,
    pub logs: String,
    pub error: Option<Error>,
}

#[derive(Clone, Debug, Serialize)]
pub struct Record {
    pub name: String,
    pub entry: PathBuf,
    pub runtime: Runtime,
    pub limits: Limits,
    pub state: String,
    pub fuel_used: u64,
    pub error: Option<Error>,
}
#[derive(Clone, Debug, Serialize)]
pub struct Stats {
    pub capacity: Limits,
    pub used: Limits,
    pub running: usize,
}

impl Stats {
    /// Maximum simultaneous active reservations, not the catalog row limit.
    pub const MAX_RUNNING: usize = crate::isolation::MAX_RUNNING;
}

/// Local host input only; never callable by the guest. The operator must control
/// all parent directories. Bound the read even if the file grows after stat.
pub(crate) fn read_capped(path: &Path, cap: usize) -> Result<Vec<u8>> {
    let meta = fs::symlink_metadata(path)?;
    if !meta.is_file() {
        return Err(Error::new(
            "E_IO",
            "expected a regular file, not a link or device",
        ));
    }
    let file = File::open(path)?;
    let meta = file.metadata()?;
    let too_big = || Error::new("E_SIZE", format!("file exceeds {cap} bytes"));
    if !meta.is_file() || meta.len() > cap as u64 {
        return Err(too_big());
    }
    let mut out = Vec::new();
    // Reserve exact size once. Never let concurrent appends trigger geometric growth.
    out.try_reserve_exact(meta.len() as usize)
        .map_err(|_| Error::new("E_MEMORY", "input buffer allocation failed"))?;
    out.resize(meta.len() as usize, 0);
    let mut file = file;
    file.read_exact(&mut out)?;
    if file.read(&mut [0u8; 1])? != 0 {
        return Err(Error::new("E_IO", "file changed during read"));
    }
    Ok(out)
}
