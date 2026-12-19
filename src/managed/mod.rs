//! Local foreground jobs. Per-job leases outlive short catalog transactions.
mod catalog;
mod input_file;
mod input_stdin;
use super::*;
use crate::session::{machines, machines_with_error_context};
use catalog::{Catalog, MAX_LOG, State, busy, discard, write_atomic};
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::path::PathBuf;
use std::time::{Duration, Instant};

/// A local pool shared by cooperating processes. Use an operator-owned
/// directory on a filesystem with working file locks and atomic rename.
#[derive(Debug, Clone)]
pub struct Managed {
    home: PathBuf,
}

struct Batch {
    specs: Vec<Spec>,
    locks: BTreeMap<String, File>,
}

fn first(reports: Vec<Report>) -> Result<Report> {
    reports
        .into_iter()
        .next()
        .ok_or_else(|| Error::new("E_STATE", "scheduler returned no outcome"))
}

impl Managed {
    pub fn new(home: PathBuf) -> Self {
        Self { home }
    }

    /// Register a configuration snapshot, not the contents of its entry file.
    pub fn create(&self, spec: Spec) -> Result<()> {
        spec.validate()?;
        self.transaction(true, |db| db.insert(spec, false))
    }

    /// Maximum number of registrations in a pool.
    pub const MAX_REGISTRATIONS: usize = catalog::MAX_ROWS;

    /// Register a batch of configuration snapshots in request order.
    /// All members must pass before the catalog is committed. Guest files
    /// are not loaded or executed; ordinary abandoned-owner recovery applies.
    pub fn create_batch(&self, specs: Vec<Spec>) -> Result<()> {
        if specs.is_empty() {
            return Err(Error::new(
                "E_CONFIG",
                "batch requires at least one registration",
            ));
        }
        if specs.len() > Self::MAX_REGISTRATIONS {
            return Err(Error::new("E_SIZE", "batch exceeds the registration limit"));
        }
        fn member_error(index: usize, error: Error) -> Error {
            Error::new(
                error.code,
                format!("batch member {}: {}", index + 1, error.message),
            )
        }
        for (index, spec) in specs.iter().enumerate() {
            spec.validate()
                .map_err(|error| member_error(index, error))?;
        }
        self.transaction(true, |db| {
            for (index, spec) in specs.into_iter().enumerate() {
                db.insert(spec, false)
                    .map_err(|error| member_error(index, error))?;
            }
            Ok(())
        })
    }

    /// Replace the configuration of an inactive named registration.
    /// The supplied name must match the spec; last-run state and logs remain.
    pub fn update(&self, name: &str, spec: Spec) -> Result<()> {
        validate_name(name)?;
        spec.validate()?;
        if spec.name != name {
            return Err(Error::new(
                "E_CONFIG",
                "registration name must match the configuration name",
            ));
        }
        self.transaction(true, |db| db.replace_spec(name, spec))
    }

    /// Return a snapshot. Environment values and guest data are omitted.
    pub fn list(&self) -> Result<Vec<Record>> {
        self.transaction(false, |db| {
            db.rows
                .iter()
                .map(|row| {
                    let spec = &row.spec;
                    let state = if row.active() && self.sidecar(&spec.name, "stop").try_exists()? {
                        "stopping"
                    } else {
                        row.state.label()
                    };
                    Ok(Record {
                        name: spec.name.clone(),
                        entry: spec.entry.clone(),
                        runtime: spec.runtime,
                        limits: spec.limits,
                        state: state.to_owned(),
                        fuel_used: row.fuel_used,
                        error: row.error.clone(),
                    })
                })
                .collect()
        })
    }
    pub fn stats(&self) -> Result<Stats> {
        self.transaction(false, |db| db.stats())
    }
    /// Logs are available after a managed run finishes. Transient runs
    /// return their report directly and never retain a separate log file.
    pub fn logs(&self, name: &str) -> Result<String> {
        self.transaction(false, |db| {
            let row = db.get(name)?;
            if !matches!(row.state, State::Stopped | State::Succeeded | State::Failed) {
                return Ok(String::new());
            }
            String::from_utf8(read_capped(&self.sidecar(name, "log"), MAX_LOG)?)
                .map_err(|_| Error::new("E_STATE", "invalid stored log"))
        })
    }
    pub fn remove(&self, name: &str) -> Result<()> {
        self.transaction(true, |db| {
            if db.get(name)?.active() {
                return Err(busy());
            }
            db.rows.retain(|r| r.spec.name != name);
            Ok(())
        })
    }

    /// Request cancellation at a subsequent scheduling boundary. Repeating
    /// this request on an inactive registration is harmless.
    pub fn stop(&self, name: &str) -> Result<()> {
        self.transaction(false, |db| {
            if db.get(name)?.active() {
                write_atomic(&self.sidecar(name, "stop"), b"stop")?;
            }
            Ok(())
        })
    }

    /// Wait for a requested stop, then instantiate a fresh registration.
    /// A timeout never causes a duplicate instance or a forced process kill.
    pub fn restart(&self, name: &str) -> Result<Report> {
        self.transaction(false, |db| {
            let row = db.get(name)?;
            if row.transient {
                return Err(busy());
            }
            if row.active() {
                write_atomic(&self.sidecar(name, "stop"), b"stop")?;
            }
            Ok(())
        })?;
        let deadline = Instant::now() + Duration::from_secs(5);
        while self.transaction(false, |db| Ok(db.get(name)?.active()))? {
            if Instant::now() >= deadline {
                return Err(busy());
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        first(self.start(&[name.to_owned()])?)
    }

    /// Admit an entire batch atomically, load the entries and run them in
    /// one scheduler until each has finished, stopped or hit its budget.
    pub fn start(&self, names: &[String]) -> Result<Vec<Report>> {
        if names.is_empty() {
            return Err(Error::new("E_CONFIG", "empty batch"));
        }
        let batch = self.transaction(true, |db| self.admit(db, names))?;
        self.execute_with(batch, |specs| {
            machines_with_error_context(specs, |name, mut error| {
                error.message = format!(
                    "batch not started: could not prepare sandbox '{name}': {}",
                    error.message
                );
                error
            })
        })
    }

    /// One-shot execution. In a managed home, reserve capacity under a
    /// temporary name. A nonexistent home selects independent, stateless
    /// execution; an inaccessible or damaged pool never falls back.
    pub fn run(&self, spec: Spec) -> Result<Report> {
        spec.validate()?;
        match fs::symlink_metadata(&self.home) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                let session = Session::new(spec.limits)?;
                return first(session.run(&[spec], |_, _| false)?);
            }
            Err(e) => return Err(e.into()),
            Ok(_) => {}
        }
        let original = spec.name.clone();
        let batch = self.transaction(true, |db| {
            let mut spec = spec;
            let name = (0..=db.rows.len())
                .map(|id| format!("transient_{id}"))
                .find(|n| !db.rows.iter().any(|r| r.spec.name == *n))
                .ok_or_else(busy)?;
            spec.name = name.clone();
            db.insert(spec, true)?;
            self.admit(db, &[name])
        })?;
        let mut report = first(self.execute(batch)?)?;
        report.name = original;
        Ok(report)
    }

    /// Run one Python guest with one explicitly selected trusted local file.
    /// The source bytes become the private file `input`; its host path is never
    /// exposed to the guest. Linux x86-64, macOS arm64, and Windows x64
    /// (MSVC) apply their respective trusted local-file restrictions.
    /// An existing managed home is refused rather than bypassed.
    pub fn run_python_with_input_file(&self, spec: Spec, path: &std::path::Path) -> Result<Report> {
        self.run_input_file(spec, path, true)
    }

    /// Run one ordinary Wasm or Python guest with one trusted local file.
    /// The bytes become the private file `input`; the host path is not
    /// exposed. Requires private files, positive storage and a nonexistent
    /// managed home. The platform-specific trusted local-file restrictions
    /// are the same as for [Self::run_python_with_input_file].
    pub fn run_with_input_file(&self, spec: Spec, path: &std::path::Path) -> Result<Report> {
        match spec.runtime {
            Runtime::Python => self.run_python_with_input_file(spec, path),
            Runtime::Wasm => self.run_input_file(spec, path, false),
        }
    }

    fn run_input_file(
        &self,
        spec: Spec,
        path: &std::path::Path,
        python_only: bool,
    ) -> Result<Report> {
        if !input_file::SUPPORTED {
            return Err(input_file::unsupported());
        }
        spec.validate()?;
        if (python_only && spec.runtime != Runtime::Python)
            || !spec.filesystem
            || spec.limits.storage == 0
        {
            return Err(Error::new(
                "E_CONFIG",
                if python_only {
                    "input file requires Python with private files and positive storage"
                } else {
                    "input file requires private files and positive storage"
                },
            ));
        }
        self.require_absent_home("input file requires a nonexistent managed home")?;
        let cap = spec
            .limits
            .storage
            .min(crate::isolation::TRANSFER_CAP as u64);
        let session = Session::new(spec.limits)?;
        session.run_with_input(spec, || input_file::read(path, cap))
    }

    /// CLI bridge for exporting the successful one-shot guest's fixed private file.
    #[doc(hidden)]
    pub fn run_with_output_file(
        &self,
        spec: Spec,
        input: Option<&std::path::Path>,
    ) -> Result<Vec<u8>> {
        if input.is_some() && !input_file::SUPPORTED {
            return Err(input_file::unsupported());
        }
        spec.validate()?;
        if !spec.filesystem || spec.limits.storage == 0 {
            return Err(Error::new(
                "E_CONFIG",
                "output file requires private files and positive storage",
            ));
        }
        self.require_absent_home(if input.is_some() {
            "input file requires a nonexistent managed home"
        } else {
            "output file requires a nonexistent managed home"
        })?;
        let cap = spec
            .limits
            .storage
            .min(crate::isolation::TRANSFER_CAP as u64);
        let session = Session::new(spec.limits)?;
        session.run_with_output(spec, || {
            input.map(|path| input_file::read(path, cap)).transpose()
        })
    }

    /// CLI bridge for an explicit one-shot stdin input.
    #[doc(hidden)]
    pub fn run_with_stdin(&self, spec: Spec) -> Result<Report> {
        let (session, cap) = self.stdin_session(&spec)?;
        session.run_with_input(spec, || input_stdin::read(cap))
    }

    /// CLI bridge for an explicit one-shot stdin input and fixed private output.
    #[doc(hidden)]
    pub fn run_with_stdin_and_output(&self, spec: Spec) -> Result<Vec<u8>> {
        let (session, cap) = self.stdin_session(&spec)?;
        session.run_with_output(spec, || input_stdin::read(cap).map(Some))
    }

    fn stdin_session(&self, spec: &Spec) -> Result<(Session, usize)> {
        input_stdin::check()?;
        spec.validate()?;
        if !spec.filesystem || spec.limits.storage == 0 {
            return Err(Error::new(
                "E_CONFIG",
                "stdin input requires private files and positive storage",
            ));
        }
        self.require_absent_home("stdin input requires a nonexistent managed home")?;
        let cap = spec
            .limits
            .storage
            .min(crate::isolation::TRANSFER_CAP as u64) as usize;
        Ok((Session::new(spec.limits)?, cap))
    }

    /// CLI bridge for two explicitly selected trusted local inputs.
    #[doc(hidden)]
    pub fn run_with_input_pair(
        &self,
        spec: Spec,
        primary: &std::path::Path,
        aux: &std::path::Path,
    ) -> Result<Report> {
        let (session, cap) = self.input_pair_session(&spec)?;
        session.run_with_inputs(spec, || Self::read_input_pair(primary, aux, cap))
    }

    /// CLI bridge for paired input and the successful guest's fixed output.
    #[doc(hidden)]
    pub fn run_with_input_pair_and_output(
        &self,
        spec: Spec,
        primary: &std::path::Path,
        aux: &std::path::Path,
    ) -> Result<Vec<u8>> {
        let (session, cap) = self.input_pair_session(&spec)?;
        session
            .run_with_inputs_and_output(spec, || Self::read_input_pair(primary, aux, cap).map(Some))
    }

    fn input_pair_session(&self, spec: &Spec) -> Result<(Session, u64)> {
        if !input_file::SUPPORTED {
            return Err(input_file::unsupported());
        }
        spec.validate()?;
        if !spec.filesystem || spec.limits.storage == 0 {
            return Err(Error::new(
                "E_CONFIG",
                "input pair requires private files and positive storage",
            ));
        }
        self.require_absent_home("input pair requires a nonexistent managed home")?;
        let cap = spec
            .limits
            .storage
            .min(crate::isolation::TRANSFER_CAP as u64);
        Ok((Session::new(spec.limits)?, cap))
    }

    fn read_input_pair(
        primary: &std::path::Path,
        aux: &std::path::Path,
        cap: u64,
    ) -> Result<crate::session::PrivateInputs> {
        let primary = input_file::read(primary, cap).map_err(|error| {
            Error::new(error.code, format!("--input-file: {}", error.message))
        })?;
        let remaining = cap
            .checked_sub(primary.len() as u64)
            .ok_or_else(|| Error::new("E_SIZE", "input exceeds private file byte limit"))?;
        let auxiliary = input_file::read(aux, remaining).map_err(|error| {
            let message = if error.code == "E_SIZE" {
                "input exceeds remaining combined file byte limit"
            } else {
                &error.message
            };
            Error::new(error.code, format!("--aux-input-file: {message}"))
        })?;
        Ok(crate::session::PrivateInputs {
            primary,
            auxiliary: Some(auxiliary),
        })
    }

    fn require_absent_home(&self, message: &'static str) -> Result<()> {
        match fs::symlink_metadata(&self.home) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(_) => Err(Error::new("E_IO", "cannot inspect managed home")),
            Ok(_) => Err(Error::new("E_STATE", message)),
        }
    }

    fn admit(&self, db: &mut Catalog, names: &[String]) -> Result<Batch> {
        let mut specs = Vec::new();
        for name in names {
            validate_name(name)?;
            let row = db.get_mut(name)?;
            if row.active() {
                return Err(busy());
            }
            row.state = State::Running;
            row.error = None;
            row.fuel_used = 0;
            specs.push(row.spec.clone());
        }
        db.stats()?; // reject overcommit before reading any guest files
        let locks = names
            .iter()
            .map(|n| Ok((n.clone(), self.acquire(n)?)))
            .collect::<Result<_>>()?;
        Ok(Batch { specs, locks })
    }

    fn execute(&self, batch: Batch) -> Result<Vec<Report>> {
        self.execute_with(batch, machines)
    }

    fn execute_with(
        &self,
        mut batch: Batch,
        prepare: fn(&[Spec]) -> Result<Vec<engine::Machine>>,
    ) -> Result<Vec<Report>> {
        let jobs = match prepare(&batch.specs) {
            Ok(jobs) => jobs,
            Err(error) => {
                self.finish_load_failure(&mut batch, &error)?;
                return Err(error);
            }
        };
        let signals: BTreeMap<_, _> = batch
            .specs
            .iter()
            .map(|s| (s.name.clone(), self.sidecar(&s.name, "stop")))
            .collect();
        let mut failure = None;
        let mut signal_error = None;
        let reports = engine::schedule_managed(
            jobs,
            |name, _| {
                let Some(signal) = signals.get(name) else {
                    signal_error = Some(Error::new("E_STATE", "unknown guest in scheduler"));
                    return true;
                };
                match signal.try_exists() {
                    Ok(requested) => requested,
                    Err(e) => {
                        signal_error = Some(e.into());
                        true
                    }
                }
            },
            |round| {
                if let Err(error) = self.finish_round_with(round, &mut batch.locks, |db, report| {
                    self.finish(db, report)
                }) {
                    failure.get_or_insert(error);
                }
            },
        );
        if let Some(error) = failure.or(signal_error) {
            return Err(error);
        }
        if !batch.locks.is_empty() {
            return Err(Error::new("E_STATE", "missing guest outcome"));
        }
        Ok(reports)
    }

    /// No guest ran. Publish all terminal rows together, then release
    /// their leases before another client can observe the committed rows.
    fn finish_load_failure(&self, batch: &mut Batch, error: &Error) -> Result<()> {
        let Batch { specs, locks } = batch;
        self.transaction_after(
            true,
            |db| {
                for spec in specs.iter() {
                    self.finish(
                        db,
                        &Report {
                            name: spec.name.clone(),
                            fuel_used: 0,
                            logs: String::new(),
                            error: Some(error.clone()),
                        },
                    )?;
                }
                Ok(())
            },
            |_| locks.clear(),
        )
    }

    /// The scheduler already dropped these Stores. Settle the records
    /// once for this queue pass, and drop only the committed leases while
    /// no other client can observe the newly terminal rows yet.
    fn finish_round_with(
        &self,
        reports: &[Report],
        locks: &mut BTreeMap<String, File>,
        mut finish: impl FnMut(&mut Catalog, &Report) -> Result<()>,
    ) -> Result<()> {
        if reports.is_empty() {
            return Ok(());
        }
        if reports
            .iter()
            .any(|report| !locks.contains_key(&report.name))
        {
            return Err(Error::new(
                "E_STATE",
                "missing execution lease at completion",
            ));
        }
        let mut row_failure = None;
        self.transaction_after(
            true,
            |db| {
                let mut succeeded = Vec::with_capacity(reports.len());
                for report in reports {
                    // The real finish performs fallible I/O before changing
                    // the row. A failed log write leaves that reservation
                    // active without discarding its successful peers.
                    match finish(db, report) {
                        Ok(()) => succeeded.push(report.name.as_str()),
                        Err(error) => {
                            row_failure.get_or_insert(error);
                        }
                    }
                }
                Ok(succeeded)
            },
            |succeeded| {
                for name in succeeded {
                    locks.remove(*name);
                }
            },
        )?;
        row_failure.map_or(Ok(()), Err)
    }

    fn finish(&self, db: &mut Catalog, report: &Report) -> Result<()> {
        let name = &report.name;
        let row = db.get_mut(name)?;
        if !row.active() {
            return Err(Error::new("E_STATE", "lost active lease"));
        }
        discard(&self.sidecar(name, "stop"))?;
        if row.transient {
            db.rows.retain(|r| r.spec.name != *name);
            return Ok(());
        }
        if report.logs.len() > MAX_LOG {
            return Err(Error::new("E_SIZE", "unexpected log size"));
        }
        write_atomic(&self.sidecar(name, "log"), report.logs.as_bytes())?;
        row.state = match report.error.as_ref().map(|e| e.code.as_str()) {
            None => State::Succeeded,
            Some("E_STOPPED") => State::Stopped,
            Some(_) => State::Failed,
        };
        row.fuel_used = report.fuel_used;
        row.error = report
            .error
            .as_ref()
            .map(|e| Error::new(&e.code, e.message.chars().take(512).collect::<String>()));
        Ok(())
    }
}

#[cfg(test)]
mod tests;
