use crate::{Error, Limits, Report, Result, Spec, engine, isolation::Pool, language};
use std::collections::BTreeMap;

pub(crate) fn machine(spec: &Spec) -> Result<engine::Machine> {
    let (wasm, source) = language::load(spec)?;
    engine::Machine::new(spec, wasm, source)
}

/// Embedded, in-process resource pool with no writable home directory.
///
/// A session reads only explicitly configured host inputs. It persists neither
/// configurations nor guest data. Share the same session to share capacity.
/// For a pool shared across CLI processes, use [crate::Managed].
///
/// ```no_run
/// use toyboxes::{config, Limits, Session};
/// let session = Session::new(Limits::pool_default())?;
/// let guest = config::load(std::path::Path::new("examples/hello.toybox"))?;
/// let reports = session.run(&[guest], |_name, _fuel| false)?;
/// if let Some(error) = &reports[0].error {
///     return Err(error.clone());
/// }
/// # Ok::<(), toyboxes::Error>(())
/// ```
pub struct Session {
    pool: Pool,
    admission: std::sync::Mutex<()>,
}

impl Session {
    pub fn new(capacity: Limits) -> Result<Self> {
        Ok(Self {
            pool: Pool::new(capacity)?,
            admission: std::sync::Mutex::new(()),
        })
    }
    /// Logical reservations held now, not process memory usage.
    pub fn used(&self) -> Limits {
        let _guard = self
            .admission
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        self.pool.used()
    }

    /// Atomically admit a batch before loading any guest. A rejected guest
    /// stops the batch before execution; a running guest's trap affects only
    /// that guest. The trusted callback receives the sandbox name and fuel
    /// already used at scheduling boundaries. Return true to cancel it.
    pub fn run(&self, specs: &[Spec], stop: impl FnMut(&str, u64) -> bool) -> Result<Vec<Report>> {
        if specs.is_empty() {
            return Err(Error::new("E_CONFIG", "empty batch"));
        }
        let guard = self
            .admission
            .lock()
            .map_err(|_| Error::new("E_STATE", "session admission mutex poisoned"))?;
        let mut leases = BTreeMap::new();
        for spec in specs {
            spec.validate()?;
            leases.insert(&spec.name, self.pool.reserve(&spec.name, spec.limits)?);
        }
        drop(guard);
        let jobs = specs.iter().map(machine).collect::<Result<Vec<_>>>()?;
        Ok(engine::schedule(jobs, stop, |report| {
            leases.remove(&report.name);
        }))
    }
}
