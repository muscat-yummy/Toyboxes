use crate::api::GuestSettings;
use crate::{Error, Limits, Report, Result, Spec, WasmJob, engine, isolation::Pool, language};
use std::collections::BTreeMap;

/// Prepare only after the caller reserves the entire batch. This scratch
/// object never outlives construction: the scheduler gets Stores, not a
/// handle retaining an unused compiled module for the entire batch.
pub(crate) fn machines(specs: &[Spec]) -> Result<Vec<engine::Machine>> {
    machines_with_error_context(specs, |_, error| error)
}

pub(crate) fn machines_with_error_context(
    specs: &[Spec],
    contextualize: fn(&str, Error) -> Error,
) -> Result<Vec<engine::Machine>> {
    #[cfg(feature = "embedded-python")]
    let mut prepared = engine::EmbeddedPythonBatch::default();
    specs
        .iter()
        .map(|spec| {
            language::load(spec)
                .and_then(|loaded| match loaded {
                    language::Loaded::Owned { wasm, source } => {
                        engine::Machine::new(spec, wasm, source)
                    }
                    #[cfg(feature = "embedded-python")]
                    language::Loaded::EmbeddedPython { source } => {
                        engine::Machine::new_embedded_python(spec, source, &mut prepared)
                    }
                })
                .map_err(|error| contextualize(&spec.name, error))
        })
        .collect()
}

pub(crate) struct PrivateInputs {
    pub primary: Vec<u8>,
    pub auxiliary: Option<Vec<u8>>,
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
        let mut leases = self.admit(specs)?;
        let jobs = machines(specs)?;
        Ok(engine::schedule(jobs, stop, |report| {
            leases.remove(&report.name);
        }))
    }

    /// Run one ordinary Wasm module directly from caller-provided bytes.
    ///
    /// Uses the same logical admission, preparation, and fuel limits as a
    /// file-backed Wasm guest. Opens no guest entry path and grants no host I/O.
    /// A running guest's failure is reported in the returned report.
    pub fn run_wasm_bytes(
        &self,
        job: &WasmJob,
        wasm: &[u8],
        stop: impl FnMut(&str, u64) -> bool,
    ) -> Result<Report> {
        let mut leases = self.admit_jobs(std::slice::from_ref(job), |job| {
            job.validate()?;
            Ok(job.settings())
        })?;
        let machine = engine::Machine::new_wasm_bytes(job, wasm)?;
        engine::schedule(vec![machine], stop, |report| {
            leases.remove(&report.name);
        })
        .into_iter()
        .next()
        .ok_or_else(|| Error::new("E_STATE", "scheduler returned no outcome"))
    }

    pub(crate) fn run_with_input(
        &self,
        spec: Spec,
        load_input: impl FnOnce() -> Result<Vec<u8>>,
    ) -> Result<Report> {
        self.run_with_inputs(spec, || {
            load_input().map(|primary| PrivateInputs {
                primary,
                auxiliary: None,
            })
        })
    }

    pub(crate) fn run_with_inputs(
        &self,
        spec: Spec,
        load_inputs: impl FnOnce() -> Result<PrivateInputs>,
    ) -> Result<Report> {
        if !spec.filesystem {
            return Err(Error::new(
                "E_CONFIG",
                "private input requires private files",
            ));
        }
        let specs = [spec];
        let mut leases = self.admit(&specs)?;
        let mut jobs = machines(&specs)?;
        let job = jobs
            .first_mut()
            .ok_or_else(|| Error::new("E_STATE", "missing prepared guest"))?;
        let inputs = load_inputs()?;
        job.seed_private_inputs(inputs.primary, inputs.auxiliary)?;
        engine::schedule(
            jobs,
            |_, _| false,
            |report| {
                leases.remove(&report.name);
            },
        )
        .into_iter()
        .next()
        .ok_or_else(|| Error::new("E_STATE", "scheduler returned no outcome"))
    }

    /// Run one guest with a fixed private `input` file and return its private
    /// `output` bytes on success. Both files share the configured private storage.
    /// Private files and positive storage are required. Input is limited to the
    /// smaller of that storage and 64 KiB, and is copied after admission and
    /// normal guest preparation. The spec's entry must be trusted as in
    /// [Self::run].
    ///
    /// Empty input and output files are valid. A missing output returns
    /// `E_NOT_FOUND`; a guest failure returns its error without output or logs.
    /// This method does not take a cancellation callback.
    pub fn run_with_private_io(&self, spec: Spec, input: &[u8]) -> Result<Vec<u8>> {
        let cap = Self::private_input_cap(&spec)?;
        if input.len() > cap {
            return Err(Error::new(
                "E_SIZE",
                "input exceeds private file byte limit",
            ));
        }
        self.run_with_output(spec, || Self::copy_private_input(input).map(Some))
    }

    /// Run one guest with fixed private `input` and `input2` files and return
    /// its private `output` bytes on success. The input pair is limited in
    /// total to the smaller of the configured private storage and 64 KiB.
    /// Both files are copied after admission and normal guest preparation.
    ///
    /// Empty inputs are valid; the output and error contract is the same as
    /// for [Self::run_with_private_io].
    pub fn run_with_private_io_pair(
        &self,
        spec: Spec,
        primary: &[u8],
        auxiliary: &[u8],
    ) -> Result<Vec<u8>> {
        let cap = Self::private_input_cap(&spec)?;
        if primary
            .len()
            .checked_add(auxiliary.len())
            .is_none_or(|total| total > cap)
        {
            return Err(Error::new(
                "E_SIZE",
                "input exceeds combined file byte limit",
            ));
        }
        self.run_with_inputs_and_output(spec, || {
            Ok(Some(PrivateInputs {
                primary: Self::copy_private_input(primary)?,
                auxiliary: Some(Self::copy_private_input(auxiliary)?),
            }))
        })
    }

    fn private_input_cap(spec: &Spec) -> Result<usize> {
        if !spec.filesystem || spec.limits.storage == 0 {
            return Err(Error::new(
                "E_CONFIG",
                "private I/O requires private files and positive storage",
            ));
        }
        Ok(spec
            .limits
            .storage
            .min(crate::isolation::TRANSFER_CAP as u64) as usize)
    }

    fn copy_private_input(input: &[u8]) -> Result<Vec<u8>> {
        let mut bytes = Vec::new();
        bytes
            .try_reserve_exact(input.len())
            .map_err(|_| Error::new("E_MEMORY", "unable to reserve private input buffer"))?;
        bytes.extend_from_slice(input);
        Ok(bytes)
    }

    pub(crate) fn run_with_output(
        &self,
        spec: Spec,
        load_input: impl FnOnce() -> Result<Option<Vec<u8>>>,
    ) -> Result<Vec<u8>> {
        self.run_with_inputs_and_output(spec, || {
            load_input().map(|input| {
                input.map(|primary| PrivateInputs {
                    primary,
                    auxiliary: None,
                })
            })
        })
    }

    pub(crate) fn run_with_inputs_and_output(
        &self,
        spec: Spec,
        load_inputs: impl FnOnce() -> Result<Option<PrivateInputs>>,
    ) -> Result<Vec<u8>> {
        let specs = [spec];
        let mut leases = self.admit(&specs)?;
        let mut job = machines(&specs)?
            .pop()
            .ok_or_else(|| Error::new("E_STATE", "missing prepared guest"))?;
        if let Some(inputs) = load_inputs()? {
            job.seed_private_inputs(inputs.primary, inputs.auxiliary)?;
        }
        engine::schedule_with_output(job, |report| {
            leases.remove(&report.name);
        })
    }

    fn admit<'s>(
        &self,
        specs: &'s [Spec],
    ) -> Result<BTreeMap<&'s String, crate::isolation::Lease>> {
        self.admit_jobs(specs, |spec| {
            spec.validate()?;
            Ok(spec.settings())
        })
    }

    fn admit_jobs<'s, T>(
        &self,
        jobs: &'s [T],
        settings: impl Fn(&'s T) -> Result<GuestSettings<'s>>,
    ) -> Result<BTreeMap<&'s String, crate::isolation::Lease>> {
        if jobs.is_empty() {
            return Err(Error::new("E_CONFIG", "empty batch"));
        }
        let guard = self
            .admission
            .lock()
            .map_err(|_| Error::new("E_STATE", "session admission mutex poisoned"))?;
        let mut leases = BTreeMap::new();
        for job in jobs {
            let spec = settings(job)?;
            leases.insert(spec.name, self.pool.reserve(spec.name, spec.limits)?);
        }
        drop(guard);
        Ok(leases)
    }
}

#[cfg(feature = "connected-io")]
mod connected {
    use super::*;
    use crate::{DEFAULT_FUEL, Runtime, isolation, net::Endpoint, read_capped};
    use std::path::PathBuf;

    /// Explicitly give one Wasm guest a dedicated connection owned by its host.
    ///
    /// This is not a serializable manifest. Ordinary [Spec] values cannot
    /// contain a socket. There is no automatic connection or grant recovery.
    /// The host must own the endpoint, module path and any supplied inputs.
    pub struct ConnectedJob {
        pub name: String,
        pub entry: PathBuf,
        pub limits: Limits,
        pub fuel: u64,
        pub env: BTreeMap<String, String>,
        pub filesystem: bool,
        endpoint: Endpoint,
    }

    impl ConnectedJob {
        /// This call transfers ownership. The guest has no private files
        /// or environment entries by default.
        pub fn new(name: String, entry: PathBuf, endpoint: Endpoint) -> Self {
            Self {
                name,
                entry,
                endpoint,
                limits: Limits {
                    storage: 0,
                    ..Limits::default()
                },
                fuel: DEFAULT_FUEL,
                env: BTreeMap::new(),
                filesystem: false,
            }
        }
        fn into_parts(self) -> (Spec, Endpoint) {
            (
                Spec {
                    name: self.name,
                    entry: self.entry,
                    limits: self.limits,
                    runtime: Runtime::Wasm,
                    fuel: self.fuel,
                    env: self.env,
                    filesystem: self.filesystem,
                },
                self.endpoint,
            )
        }
    }

    impl Session {
        /// Run one or more explicitly connected modules in this session.
        ///
        /// Unlike [Session::run], this call consumes the jobs. No guest gets
        /// another job's connection, and no connection is retained for a future
        /// run. Admission and stop behavior are identical. The endpoint belongs
        /// to the trusted host until handed to this call; its setup, kernel
        /// queues and transport behavior are outside the logical memory quota.
        pub fn run_connected(
            &self,
            jobs: Vec<ConnectedJob>,
            stop: impl FnMut(&str, u64) -> bool,
        ) -> Result<Vec<Report>> {
            if jobs.len() > isolation::MAX_RUNNING {
                return Err(Error::new("E_POOL", "batch exceeds the session job limit"));
            }
            let (specs, endpoints): (Vec<_>, Vec<_>) =
                jobs.into_iter().map(ConnectedJob::into_parts).unzip();
            let mut leases = self.admit(&specs)?;
            let machines = specs
                .iter()
                .zip(endpoints)
                .map(|(spec, endpoint)| {
                    let wasm = read_capped(&spec.entry, isolation::module_cap(spec))?;
                    engine::Machine::new_connected(spec, wasm, endpoint)
                })
                .collect::<Result<Vec<_>>>()?;
            Ok(engine::schedule(machines, stop, |report| {
                leases.remove(&report.name);
            }))
        }
    }
}
#[cfg(feature = "connected-io")]
pub use connected::ConnectedJob;
