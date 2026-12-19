use std::collections::{BTreeMap, VecDeque};
use std::fmt;
use std::ops::Range;
use std::thread;
use std::time::Duration;
use std::time::Instant;

use wasmi::{
    Caller, CompilationMode, Config, EnforcedLimits, Engine, ExternType, Linker, Memory, Module,
    Store, StoreLimits, StoreLimitsBuilder, TrapCode, TypedFunc, TypedResumableCall,
    TypedResumableCallHostTrap, TypedResumableCallOutOfFuel, Val, ValType,
};

use crate::api::GuestSettings;
use crate::isolation::{self, LOG_CAP, MAX_ENV_KEY_BYTES, MAX_PATH_BYTES, TRANSFER_CAP, Vfs};
#[cfg(feature = "connected-io")]
use crate::net::{Endpoint, MAX_TRANSFER as NET_TRANSFER};
use crate::preflight::GuestProfile;
use crate::{Error, Report, Result, Spec, WasmJob, preflight};

const NAMESPACE: &str = "toyboxes";
const SOURCE_CAP: usize = 1 << 20;
const MAX_VALUE_STACK: usize = 256 << 10;
const GRANT_INTERVAL: Duration = Duration::from_millis(2);
const STOP_PROBE_INTERVAL: Duration = Duration::from_millis(10);
const FUEL_PER_MILLICORE: u64 = 500;
const MAX_TURN_FUEL: u64 = 1 << 20;
const CALL_BASE_FUEL: u64 = 64;
const CALL_BYTES_PER_FUEL: u64 = 16;
const BAD_ARG: i32 = -1;
const NOT_FOUND: i32 = -2;
const NO_CAPACITY: i32 = -3;
const QUOTA: i32 = -4;
const DENIED: i32 = -5;

struct State {
    limits: StoreLimits,
    env: BTreeMap<String, String>,
    source: Vec<u8>,
    logs: Vec<u8>,
    files: Vfs,
    #[cfg(feature = "connected-io")]
    endpoint: Option<Endpoint>,
}

#[derive(Clone, Copy, Debug)]
enum Call {
    Log(i32, i32),
    Source(i32, i32),
    Env(i32, i32, i32, i32),
    Read(i32, i32, i32, i32),
    Write(i32, i32, i32, i32),
    #[cfg(feature = "connected-io")]
    NetSend(i32, i32),
    #[cfg(feature = "connected-io")]
    NetRecv(i32, i32),
}

impl Call {
    fn fuel(self) -> u64 {
        // Clamp malformed arguments before charging. Every request is charged a
        // base cost; invalid arguments cannot turn a pause into an unmetered loop.
        let bounded = |n: i32, cap: usize| u64::from(n.max(0) as u32).min(cap as u64);
        let size = match self {
            Self::Log(_, len) => bounded(len, TRANSFER_CAP),
            Self::Source(_, cap) => bounded(cap, SOURCE_CAP),
            #[cfg(feature = "connected-io")]
            Self::NetSend(_, len) | Self::NetRecv(_, len) => {
                return 256 + bounded(len, NET_TRANSFER).div_ceil(4);
            }
            Self::Env(_, len, _, cap)
            | Self::Read(_, len, _, cap)
            | Self::Write(_, len, _, cap) => {
                bounded(len, MAX_PATH_BYTES) + bounded(cap, TRANSFER_CAP)
            }
        };
        CALL_BASE_FUEL + size.div_ceil(CALL_BYTES_PER_FUEL)
    }

    fn execute(self, memory: Memory, store: &mut Store<State>) -> i32 {
        let (mem, state) = memory.data_and_store_mut(store);
        match self {
            Self::Log(ptr, len) => {
                let Some(src) = span(mem, ptr, len, TRANSFER_CAP) else {
                    return BAD_ARG;
                };
                if src.len() > LOG_CAP - state.logs.len() {
                    return QUOTA;
                }
                state.logs.extend_from_slice(&mem[src]);
                len
            }
            Self::Source(ptr, cap) => copy_to_guest(mem, &state.source, ptr, cap, SOURCE_CAP),
            #[cfg(feature = "connected-io")]
            Self::NetSend(ptr, len) | Self::NetRecv(ptr, len) => {
                let Some(buffer) = span(mem, ptr, len, NET_TRANSFER) else {
                    return BAD_ARG;
                };
                let Some(endpoint) = &mut state.endpoint else {
                    return DENIED;
                };
                // No retries, blocking waits, connect, or address handling here.
                if matches!(self, Self::NetSend(..)) {
                    endpoint.send(&mem[buffer])
                } else {
                    endpoint.recv(&mut mem[buffer])
                }
            }
            Self::Env(ptr, len, dst, cap) | Self::Read(ptr, len, dst, cap) => {
                let key_cap = if matches!(self, Self::Env(..)) {
                    MAX_ENV_KEY_BYTES
                } else {
                    MAX_PATH_BYTES
                };
                let Some(range) = span(mem, ptr, len, key_cap) else {
                    return BAD_ARG;
                };
                let Ok(key) = std::str::from_utf8(&mem[range]) else {
                    return BAD_ARG;
                };
                if key.is_empty() {
                    return BAD_ARG;
                }
                let data = match self {
                    Self::Env(..) => match state.env.get(key) {
                        Some(value) => value.as_bytes(),
                        None => return NOT_FOUND,
                    },
                    _ => match state.files.read(key) {
                        Ok(value) => value,
                        Err(error) => return abi_error(error),
                    },
                };
                copy_to_guest(mem, data, dst, cap, TRANSFER_CAP)
            }
            Self::Write(ptr, len, src, size) => {
                let (Some(key), Some(src)) = (
                    span(mem, ptr, len, MAX_PATH_BYTES),
                    span(mem, src, size, TRANSFER_CAP),
                ) else {
                    return BAD_ARG;
                };
                let Ok(key) = std::str::from_utf8(&mem[key]) else {
                    return BAD_ARG;
                };
                match state.files.write(key, &mem[src]) {
                    Ok(()) => size,
                    Err(error) => abi_error(error),
                }
            }
        }
    }
}

impl fmt::Display for Call {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("ToyBoxes host call pending")
    }
}

impl std::error::Error for Call {}
impl wasmi::errors::HostError for Call {}

fn abi_error(error: Error) -> i32 {
    match error.code.as_str() {
        "E_NOT_FOUND" => NOT_FOUND,
        "E_QUOTA" | "E_MEMORY" => QUOTA,
        "E_DENIED" => DENIED,
        _ => BAD_ARG,
    }
}

fn span(mem: &[u8], ptr: i32, len: i32, cap: usize) -> Option<Range<usize>> {
    let n = usize::try_from(len).ok().filter(|&n| n <= cap)?;
    let start = ptr as u32 as usize;
    let end = start.checked_add(n)?;
    (end <= mem.len()).then_some(start..end)
}

fn copy_to_guest(mem: &mut [u8], src: &[u8], ptr: i32, len: i32, cap: usize) -> i32 {
    if ptr == 0 && len == 0 {
        return src.len() as i32;
    }
    let Some(dst) = span(mem, ptr, len, cap) else {
        return BAD_ARG;
    };
    if src.len() > dst.len() {
        return NO_CAPACITY;
    }
    mem[dst.start..dst.start + src.len()].copy_from_slice(src);
    src.len() as i32
}

fn link(engine: &Engine, profile: GuestProfile) -> Result<Linker<State>> {
    macro_rules! link {
        ($linker:ident, $name:literal, $call:ident, $($x:ident),+) => {
            $linker
                .func_wrap(NAMESPACE, $name, |_: Caller<'_, State>, $($x: i32),+| -> std::result::Result<i32, wasmi::Error> {
                    Err(wasmi::Error::host(Call::$call($($x),+)))
                })
                .map_err(|_| Error::new("E_ENGINE", "failed to set up capability imports"))?;
        }
    }
    let mut linker = Linker::new(engine);
    link!(linker, "log", Log, ptr, len);
    if profile == GuestProfile::Python {
        link!(linker, "source", Source, ptr, cap);
    }
    #[cfg(feature = "connected-io")]
    if profile == GuestProfile::Connected {
        link!(linker, "net_send", NetSend, ptr, len);
        link!(linker, "net_recv", NetRecv, ptr, cap);
    }
    link!(linker, "env", Env, key, len, dst, cap);
    link!(linker, "read", Read, key, len, dst, cap);
    link!(linker, "write", Write, key, len, src, size);
    Ok(linker)
}

fn check_module(module: &Module, profile: GuestProfile) -> Result<bool> {
    let imports = module.imports();
    let count = imports.len();
    let mut has_source = false;
    if count > preflight::MAX_IMPORTS as usize {
        return Err(Error::new("E_IMPORT", "too many imports"));
    }
    for import in imports {
        let arity = preflight::capability_arity(import.module(), import.name(), profile)
            .ok_or_else(|| {
                Error::new(
                    "E_IMPORT",
                    "import is not in the ToyBoxes capability ABI for this runtime",
                )
            })?;
        has_source |= (import.module(), import.name()) == (NAMESPACE, "source");
        match import.ty() {
            ExternType::Func(ty)
                if ty.params().len() == usize::from(arity)
                    && ty.params().iter().all(|&param| param == ValType::I32)
                    && ty.results() == [ValType::I32] => {}
            _ => {
                return Err(Error::new(
                    "E_IMPORT",
                    "wrong type for ToyBoxes capability import",
                ));
            }
        }
    }

    if profile == GuestProfile::Python && !has_source {
        return Err(Error::new(
            "E_IMPORT",
            "the Python runtime must import toyboxes.source",
        ));
    }
    if count != 0 && !matches!(module.get_export("memory"), Some(ExternType::Memory(_))) {
        return Err(Error::new(
            "E_ENTRY",
            "a module using capabilities must export its linear memory as 'memory'",
        ));
    }
    if !matches!(module.get_export("_start"), Some(ExternType::Func(ty)) if ty.params().is_empty() && ty.results().is_empty())
    {
        return Err(Error::new("E_ENTRY", "module must export _start: () -> ()"));
    }
    Ok(count != 0)
}

enum Continuation {
    Start(TypedFunc<(), ()>),
    Fuel(TypedResumableCallOutOfFuel<()>),
    Host(TypedResumableCallHostTrap<()>, Call),
}

impl Continuation {
    fn needs(&self) -> u64 {
        match self {
            Self::Start(_) => 0,
            Self::Fuel(wait) => wait.required_fuel(),
            Self::Host(_, call) => call.fuel(),
        }
    }
}

struct PreparedModule {
    module: Module,
    profile: GuestProfile,
    uses_host: bool,
}

impl PreparedModule {
    fn prepare(spec: &Spec, wasm: &[u8], source: &[u8], profile: GuestProfile) -> Result<Self> {
        Self::validate_input(spec, wasm, source, profile)?;
        Self::compile(wasm, profile)
    }

    fn validate_input(
        spec: &Spec,
        wasm: &[u8],
        source: &[u8],
        profile: GuestProfile,
    ) -> Result<()> {
        spec.validate()?;
        Self::validate_guest_input(spec.settings(), wasm, source, profile)
    }

    fn validate_guest_input(
        spec: GuestSettings<'_>,
        wasm: &[u8],
        source: &[u8],
        profile: GuestProfile,
    ) -> Result<()> {
        if wasm.len() > isolation::MODULE_CAP
            || source.len() > isolation::source_cap_for(spec.runtime)
        {
            return Err(Error::new("E_SIZE", "guest input exceeds its size limit"));
        }
        preflight::check(wasm, spec, profile)
    }

    fn compile(wasm: &[u8], profile: GuestProfile) -> Result<Self> {
        let mut config = Config::default();
        config
            .compilation_mode(CompilationMode::Eager)
            .consume_fuel(true)
            .allow_start_fn(false)
            .ignore_custom_sections(true)
            .enforced_limits(EnforcedLimits::strict())
            .wasm_multi_memory(false)
            .wasm_custom_page_sizes(false)
            .wasm_tail_call(false)
            .set_min_stack_height(4096)
            .set_max_stack_height(MAX_VALUE_STACK)
            .set_max_recursion_depth(512)
            .set_max_cached_stacks(0);
        let engine = Engine::new(&config);
        let module = Module::new(&engine, wasm).map_err(|err| {
            Error::new("E_MODULE", format!("invalid or unsupported module: {err}"))
        })?;
        let uses_host = check_module(&module, profile)?;
        Ok(Self {
            module,
            profile,
            uses_host,
        })
    }
}

pub(crate) fn check_wasm_preparation(spec: &Spec, wasm: &[u8]) -> Result<()> {
    PreparedModule::prepare(spec, wasm, &[], GuestProfile::Wasm).map(drop)
}

/// A preparation scope for one admitted batch. Only the compiled-in Python
/// interpreter can enter this slot. Discard it once the batch is prepared.
#[cfg(feature = "embedded-python")]
#[derive(Default)]
pub(crate) struct EmbeddedPythonBatch {
    interpreter: Option<PreparedModule>,
    #[cfg(test)]
    translations: usize,
}

pub(crate) struct Machine {
    name: String,
    millicores: u32,
    quantum: u64,
    remaining: u64,
    used: u64,
    credit: u64,
    next: Option<Continuation>,
    memory: Option<Memory>,
    store: Store<State>,
}

impl Machine {
    pub(crate) fn seed_private_inputs(
        &mut self,
        data: Vec<u8>,
        auxiliary: Option<Vec<u8>>,
    ) -> Result<()> {
        self.store.data_mut().files.seed_inputs(data, auxiliary)
    }

    pub(crate) fn new(spec: &Spec, wasm: Vec<u8>, source: Vec<u8>) -> Result<Self> {
        Self::new_inner(
            spec,
            wasm,
            source,
            #[cfg(feature = "connected-io")]
            None,
        )
    }

    #[cfg(feature = "connected-io")]
    pub(crate) fn new_connected(spec: &Spec, wasm: Vec<u8>, endpoint: Endpoint) -> Result<Self> {
        if spec.runtime != crate::Runtime::Wasm {
            return Err(Error::new(
                "E_IMPORT",
                "connected I/O is available only to a Wasm SDK guest",
            ));
        }
        Self::new_inner(spec, wasm, Vec::new(), Some(endpoint))
    }

    fn new_inner(
        spec: &Spec,
        wasm: Vec<u8>,
        source: Vec<u8>,
        #[cfg(feature = "connected-io")] endpoint: Option<Endpoint>,
    ) -> Result<Self> {
        let profile = spec.runtime.into();
        #[cfg(feature = "connected-io")]
        let profile = if endpoint.is_some() {
            GuestProfile::Connected
        } else {
            profile
        };
        // Files and connected jobs always get an independent engine.
        let prepared = PreparedModule::prepare(spec, &wasm, &source, profile)?;
        drop(wasm);
        Self::instantiate(
            spec.settings(),
            source,
            &prepared,
            #[cfg(feature = "connected-io")]
            endpoint,
        )
    }

    #[cfg(feature = "embedded-python")]
    pub(crate) fn new_embedded_python(
        spec: &Spec,
        source: Vec<u8>,
        batch: &mut EmbeddedPythonBatch,
    ) -> Result<Self> {
        if spec.runtime != crate::Runtime::Python {
            return Err(Error::new(
                "E_IMPORT",
                "embedded Python requires the Python runtime",
            ));
        }
        let wasm = crate::language::EMBEDDED_PYTHON_WASM;
        let profile = GuestProfile::Python;
        // Do this even on a hit: the effective initial-memory limit and
        // input envelope are properties of this job, not of the compiled code.
        PreparedModule::validate_input(spec, wasm, &source, profile)?;
        let prepared = match &mut batch.interpreter {
            Some(prepared) => prepared,
            None => {
                let compiled = PreparedModule::compile(wasm, profile)?;
                #[cfg(test)]
                {
                    batch.translations += 1;
                }
                batch.interpreter.insert(compiled)
            }
        };
        Self::instantiate(
            spec.settings(),
            source,
            prepared,
            #[cfg(feature = "connected-io")]
            None,
        )
    }

    pub(crate) fn new_wasm_bytes(job: &WasmJob, wasm: &[u8]) -> Result<Self> {
        job.validate()?;
        let settings = job.settings();
        let profile = GuestProfile::Wasm;
        PreparedModule::validate_guest_input(settings, wasm, &[], profile)?;
        let prepared = PreparedModule::compile(wasm, profile)?;
        Self::instantiate(
            settings,
            Vec::new(),
            &prepared,
            #[cfg(feature = "connected-io")]
            None,
        )
    }

    fn instantiate(
        spec: GuestSettings<'_>,
        source: Vec<u8>,
        prepared: &PreparedModule,
        #[cfg(feature = "connected-io")] endpoint: Option<Endpoint>,
    ) -> Result<Self> {
        let engine = prepared.module.engine();
        let memory_cap = isolation::linear_memory_cap_for(spec);
        let mut logs = Vec::new();
        logs.try_reserve_exact(LOG_CAP)
            .map_err(|_| Error::new("E_MEMORY", "unable to reserve log buffer"))?;
        let limits = StoreLimitsBuilder::new()
            .memory_size(memory_cap)
            .memories(1)
            .tables(1)
            .table_elements(preflight::MAX_TABLE_ENTRIES as usize)
            .instances(1)
            .build();
        let mut store = Store::new(
            engine,
            State {
                limits,
                env: spec.env.clone(),
                source,
                logs,
                files: Vfs::new(spec.limits.storage, spec.filesystem)?,
                #[cfg(feature = "connected-io")]
                endpoint,
            },
        );
        store.limiter(|s| &mut s.limits);
        let instance = link(engine, prepared.profile)?
            .instantiate_and_start(&mut store, &prepared.module)
            .map_err(|err| {
                use wasmi::errors::{ErrorKind, InstantiationError, MemoryError, TableError};
                let code = match err.kind() {
                    ErrorKind::Memory(memory)
                    | ErrorKind::Instantiation(InstantiationError::FailedToInstantiateMemory(
                        memory,
                    )) if matches!(
                        memory,
                        MemoryError::OutOfSystemMemory
                            | MemoryError::ResourceLimiterDeniedAllocation
                            | MemoryError::MinimumSizeOverflow
                    ) =>
                    {
                        "E_MEMORY"
                    }
                    ErrorKind::Table(table)
                    | ErrorKind::Instantiation(InstantiationError::FailedToInstantiateTable(
                        table,
                    )) if matches!(
                        table,
                        TableError::OutOfSystemMemory
                            | TableError::ResourceLimiterDeniedAllocation
                            | TableError::MinimumSizeOverflow
                    ) =>
                    {
                        "E_MEMORY"
                    }
                    _ => "E_INSTANTIATE",
                };
                Error::new(code, format!("could not instantiate module: {err}"))
            })?;
        let memory = instance.get_memory(&store, "memory");
        if prepared.uses_host && memory.is_none() {
            return Err(Error::new("E_ENTRY", "required memory export missing"));
        }
        let start = instance
            .get_typed_func::<(), ()>(&store, "_start")
            .map_err(|_| Error::new("E_ENTRY", "could not resolve _start"))?;
        let quantum = u64::from(spec.limits.cpu) * FUEL_PER_MILLICORE;
        Ok(Self {
            name: spec.name.clone(),
            millicores: spec.limits.cpu,
            quantum,
            remaining: spec.fuel,
            used: 0,
            credit: 0,
            next: Some(Continuation::Start(start)),
            memory,
            store,
        })
    }

    fn turn(&mut self) -> Result<bool> {
        self.credit = self.credit.saturating_add(self.quantum).min(MAX_TURN_FUEL);
        loop {
            let Some(next) = self.next.take() else {
                return Err(Error::new("E_ENGINE", "missing execution continuation"));
            };
            let needed = next.needs();
            if needed > self.remaining {
                return Err(Error::new(
                    "E_FUEL",
                    "not enough lifetime fuel for the next operation",
                ));
            }
            if needed > MAX_TURN_FUEL {
                return Err(Error::new(
                    "E_QUANTUM",
                    "operation exceeds the maximum fuel in a scheduler turn",
                ));
            }
            if needed > self.credit {
                self.next = Some(next);
                return Ok(false);
            }
            let fuel = self.credit.min(self.remaining);
            self.store
                .set_fuel(fuel)
                .map_err(|_| Error::new("E_ENGINE", "could not set fuel"))?;
            let step = match next {
                Continuation::Start(start) => start.call_resumable(&mut self.store, ()),
                Continuation::Fuel(wait) => wait.resume(&mut self.store),
                Continuation::Host(wait, call) => {
                    self.charge(needed);
                    self.store
                        .set_fuel(fuel - needed)
                        .map_err(|_| Error::new("E_ENGINE", "could not meter host call"))?;
                    let memory = self
                        .memory
                        .ok_or_else(|| Error::new("E_ENTRY", "required memory export missing"))?;
                    let result = call.execute(memory, &mut self.store);
                    wait.resume(&mut self.store, &[Val::I32(result)])
                }
            };
            let left = self
                .store
                .get_fuel()
                .map_err(|_| Error::new("E_ENGINE", "could not read fuel"))?;
            let interpreter_fuel = self
                .credit
                .min(self.remaining)
                .checked_sub(left)
                .ok_or_else(|| Error::new("E_ENGINE", "fuel unexpectedly increased"))?;
            self.charge(interpreter_fuel);
            match step {
                Ok(TypedResumableCall::Finished(())) => return Ok(true),
                Ok(TypedResumableCall::OutOfFuel(wait)) => {
                    // If the runtime reports an impossible request, fail closed.
                    if wait.required_fuel() <= left {
                        return Err(Error::new(
                            "E_ENGINE",
                            "interpreter could not progress with reserved fuel",
                        ));
                    }
                    self.next = Some(Continuation::Fuel(wait));
                }
                Ok(TypedResumableCall::HostTrap(wait)) => {
                    // This marker is produced only by the registered imports.
                    // Do not resume unexpected host faults.
                    let Some(call) = wait.host_error().downcast_ref::<Call>().copied() else {
                        return Err(Error::new("E_ENGINE", "unexpected host fault"));
                    };
                    self.next = Some(Continuation::Host(wait, call));
                }
                Err(err) => {
                    let code = match err.as_trap_code() {
                        Some(TrapCode::OutOfFuel) => "E_FUEL",
                        Some(TrapCode::GrowthOperationLimited) => "E_MEMORY",
                        _ => "E_TRAP",
                    };
                    return Err(Error::new(code, format!("guest trapped: {err}")));
                }
            }
        }
    }

    fn charge(&mut self, used: u64) {
        self.credit -= used;
        self.remaining -= used;
        self.used += used;
    }

    fn finish(self, error: Option<Error>) -> Report {
        let Self {
            name,
            used,
            next,
            store,
            ..
        } = self;
        // Drop resumable stack before the store, then release all guest state
        // except the bounded log before the lifecycle callback runs.
        drop(next);
        let State { logs, .. } = store.into_data();
        let logs = match String::from_utf8(logs) {
            Ok(s) => s,
            Err(e) => String::from_utf8_lossy(e.as_bytes()).into_owned(),
        };
        Report {
            name,
            fuel_used: used,
            logs,
            error,
        }
    }
}

struct Scheduled {
    machine: Machine,
    grant_at: Instant,
    stop_at: Instant,
}

impl Scheduled {
    fn next_visit(&self) -> Instant {
        self.grant_at.min(self.stop_at)
    }
}

/// Run in queue order, notifying the SDK immediately after dropping each box.
pub(crate) fn schedule(
    jobs: Vec<Machine>,
    stop: impl FnMut(&str, u64) -> bool,
    finish: impl FnMut(&Report),
) -> Vec<Report> {
    schedule_inner(jobs, stop, finish, |_| {}, |_| {})
}

/// Notify Managed of the boxes already finished in each normal queue pass.
/// A pass is not extended to wait for other boxes to finish.
pub(crate) fn schedule_managed(
    jobs: Vec<Machine>,
    stop: impl FnMut(&str, u64) -> bool,
    finish_round: impl FnMut(&[Report]),
) -> Vec<Report> {
    schedule_inner(jobs, stop, |_| {}, finish_round, |_| {})
}

pub(crate) fn schedule_with_output(job: Machine, finish: impl FnMut(&Report)) -> Result<Vec<u8>> {
    let mut output = None;
    let reports = schedule_inner(
        vec![job],
        |_, _| false,
        finish,
        |_| {},
        |machine| {
            output = Some(machine.store.data_mut().files.take_output());
        },
    );
    let report = reports
        .into_iter()
        .next()
        .ok_or_else(|| Error::new("E_STATE", "scheduler returned no outcome"))?;
    if let Some(error) = report.error {
        return Err(error);
    }
    output.ok_or_else(|| Error::new("E_STATE", "scheduler returned no private output outcome"))?
}

fn schedule_inner(
    jobs: Vec<Machine>,
    mut stop: impl FnMut(&str, u64) -> bool,
    mut finish_one: impl FnMut(&Report),
    mut finish_round: impl FnMut(&[Report]),
    mut on_success: impl FnMut(&mut Machine),
) -> Vec<Report> {
    let first = Instant::now();
    let mut queue: VecDeque<_> = jobs
        .into_iter()
        .map(|machine| Scheduled {
            machine,
            grant_at: first,
            stop_at: first,
        })
        .collect();
    let mut results = Vec::with_capacity(queue.len());
    while !queue.is_empty() {
        let round_start = results.len();
        for _ in 0..queue.len() {
            let Some(mut next) = queue.pop_front() else {
                break;
            };
            let now = Instant::now();
            if now < next.next_visit() {
                queue.push_back(next);
                continue;
            }
            let machine = &mut next.machine;
            if !stop(&machine.name, machine.used) {
                next.stop_at = now + STOP_PROBE_INTERVAL;
                if Instant::now() < next.grant_at {
                    queue.push_back(next);
                    continue;
                }
                let started = Instant::now();
                let step = machine.turn();
                let delay = (started.elapsed().saturating_mul(1000) / machine.millicores)
                    .max(GRANT_INTERVAL);
                let error = match step {
                    Ok(false) => {
                        // No catch-up turns. Starting another box does not reset this
                        // box's own backoff, so slow peers do not monopolize the queue.
                        next.grant_at = started + delay;
                        queue.push_back(next);
                        continue;
                    }
                    Ok(true) => None,
                    Err(error) => Some(error),
                };
                if error.is_none() {
                    on_success(machine);
                }
                let report = next.machine.finish(error);
                finish_one(&report);
                results.push(report);
            } else {
                let report = next.machine.finish(Some(Error::new(
                    "E_STOPPED",
                    "stopped between scheduler turns",
                )));
                finish_one(&report);
                results.push(report);
            }
        }
        if round_start != results.len() {
            finish_round(&results[round_start..]);
        }
        if let Some(deadline) = queue.iter().map(Scheduled::next_visit).min() {
            let delay = deadline.saturating_duration_since(Instant::now());
            if !delay.is_zero() {
                thread::sleep(delay);
            }
        }
    }
    results
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Limits, Runtime};
    use std::cell::{Cell, RefCell};

    fn spec(fuel: u64) -> Spec {
        Spec {
            name: "test".into(),
            entry: std::env::current_dir().unwrap().join("test.wasm"),
            runtime: Runtime::Wasm,
            limits: Limits {
                cpu: 1,
                ..Limits::default()
            },
            fuel,
            env: BTreeMap::new(),
            filesystem: false,
        }
    }

    fn finish_fixture() -> Vec<Machine> {
        let short = wat::parse_str(r#"(module (func (export "_start")))"#).unwrap();
        let long = wat::parse_str(
            r#"(module (func (export "_start")
                (local i32)
                i32.const 10000 local.set 0
                loop
                    local.get 0 i32.const 1 i32.sub local.tee 0 br_if 0
                end
            ))"#,
        )
        .unwrap();
        let mut spec = spec(100_000);
        [("first", &short), ("second", &short), ("later", &long)]
            .into_iter()
            .map(|(name, wasm)| {
                spec.name = name.into();
                Machine::new(&spec, wasm.clone(), Vec::new()).unwrap()
            })
            .collect()
    }

    #[test]
    fn sdk_reports_immediately_and_managed_reports_nonempty_rounds_in_same_order() {
        #[derive(Debug, Eq, PartialEq)]
        enum Event {
            Visit(String),
            Finished(Vec<String>),
        }
        use Event::{Finished, Visit};

        let immediate = RefCell::new(Vec::new());
        let sdk = schedule(
            finish_fixture(),
            |name, used| {
                immediate.borrow_mut().push(Visit(name.to_owned()));
                name == "later" && used > 700
            },
            |report| {
                immediate
                    .borrow_mut()
                    .push(Finished(vec![report.name.clone()]))
            },
        );
        let immediate = immediate.into_inner();
        assert_eq!(
            &immediate[..5],
            &[
                Visit("first".into()),
                Finished(vec!["first".into()]),
                Visit("second".into()),
                Finished(vec!["second".into()]),
                Visit("later".into()),
            ]
        );

        let rounds = RefCell::new(Vec::new());
        let managed = schedule_managed(
            finish_fixture(),
            |name, used| {
                rounds.borrow_mut().push(Visit(name.to_owned()));
                name == "later" && used > 700
            },
            |reports| {
                assert!(!reports.is_empty());
                rounds.borrow_mut().push(Finished(
                    reports.iter().map(|report| report.name.clone()).collect(),
                ));
            },
        );
        let rounds = rounds.into_inner();
        assert_eq!(
            &rounds[..4],
            &[
                Visit("first".into()),
                Visit("second".into()),
                Visit("later".into()),
                Finished(vec!["first".into(), "second".into()]),
            ]
        );
        let finished: Vec<_> = rounds
            .iter()
            .filter_map(|event| match event {
                Finished(names) => Some(names.iter().map(String::as_str).collect::<Vec<_>>()),
                Visit(_) => None,
            })
            .collect();
        assert_eq!(finished, vec![vec!["first", "second"], vec!["later"]]);
        assert_eq!(managed[2].error.as_ref().unwrap().code, "E_STOPPED");
        assert_eq!(
            serde_json::to_value(sdk).unwrap(),
            serde_json::to_value(managed).unwrap()
        );
    }

    #[test]
    fn empty_managed_queue_does_not_call_finish() {
        let reports = schedule_managed(
            Vec::new(),
            |_, _| panic!("unexpected visit"),
            |_| panic!("unexpected completion"),
        );
        assert!(reports.is_empty());
    }

    const LOG: &str = r#"(module
        (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
        (memory (export "memory") 1)
        (data (i32.const 0) "A")
        (func (export "_start")
          i32.const 0 i32.const 8192 call $log
          i32.const 8192 i32.ne
          if unreachable end
        ))"#;

    #[cfg(feature = "connected-io")]
    #[test]
    fn network_requests_have_finite_positive_fuel_costs() {
        assert_eq!(Call::NetSend(0, -1).fuel(), 256);
        assert_eq!(Call::NetRecv(0, 3).fuel(), 257);
        assert_eq!(Call::NetSend(0, NET_TRANSFER as i32).fuel(), 1_280);
        assert_eq!(Call::NetRecv(0, i32::MAX).fuel(), 1_280);
    }

    #[cfg(feature = "connected-io")]
    #[test]
    fn socket_is_not_called_if_fuel_cannot_cover_the_operation() {
        use std::io::Read;
        use std::net::{Ipv4Addr, TcpListener, TcpStream};

        let timeout = Duration::from_secs(2);
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let stream = TcpStream::connect_timeout(&listener.local_addr().unwrap(), timeout).unwrap();
        let (mut peer, _) = listener.accept().unwrap();
        peer.set_read_timeout(Some(timeout)).unwrap();
        let endpoint = Endpoint::tcp(stream, crate::net::Budget::default()).unwrap();
        let wasm = wat::parse_str(
            r#"(module
                (import "toyboxes" "net_send" (func $send (param i32 i32) (result i32)))
                (memory (export "memory") 1)
                (data (i32.const 0) "data")
                (func (export "_start")
                  i32.const 0 i32.const 4 call $send drop))"#,
        )
        .unwrap();

        let machine = Machine::new_connected(&spec(100), wasm, endpoint).unwrap();
        let reports = schedule(vec![machine], |_, _| false, |_| {});
        assert_eq!(reports[0].error.as_ref().unwrap().code, "E_FUEL");
        assert!((1..=100).contains(&reports[0].fuel_used));
        let mut no_data = [0u8; 4];
        assert_eq!(peer.read(&mut no_data).unwrap(), 0);
    }

    #[cfg(feature = "embedded-python")]
    #[test]
    fn embedded_code_lives_for_one_batch_and_never_shares_with_file_guests() {
        let mut spec = spec(crate::DEFAULT_FUEL);
        spec.runtime = Runtime::Python;
        spec.env.insert("COLOR".into(), "red".into());
        let mut batch = EmbeddedPythonBatch::default();
        let first = Machine::new_embedded_python(&spec, b"print(1)".to_vec(), &mut batch).unwrap();
        spec.env.insert("COLOR".into(), "blue".into());
        let second = Machine::new_embedded_python(&spec, b"print(2)".to_vec(), &mut batch).unwrap();
        assert_eq!(batch.translations, 1);
        assert!(Engine::same(first.store.engine(), second.store.engine()));
        assert_eq!(first.store.data().source, b"print(1)");
        assert_eq!(second.store.data().source, b"print(2)");
        assert_eq!(first.store.data().env["COLOR"], "red");
        assert_eq!(second.store.data().env["COLOR"], "blue");

        let file_guest = Machine::new(
            &spec,
            crate::language::EMBEDDED_PYTHON_WASM.to_vec(),
            Vec::new(),
        )
        .unwrap();
        assert!(!Engine::same(
            first.store.engine(),
            file_guest.store.engine()
        ));
        let other_batch =
            Machine::new_embedded_python(&spec, Vec::new(), &mut EmbeddedPythonBatch::default())
                .unwrap();
        assert!(!Engine::same(
            first.store.engine(),
            other_batch.store.engine()
        ));

        let weak = first.store.engine().weak();
        drop(batch);
        drop(first);
        assert!(weak.upgrade().is_some());
        drop(second);
        assert!(weak.upgrade().is_none());
    }

    #[cfg(feature = "embedded-python")]
    #[test]
    fn an_embed_cache_hit_does_not_skip_a_new_jobs_limits() {
        let mut spec = spec(crate::DEFAULT_FUEL);
        spec.runtime = Runtime::Python;
        let mut batch = EmbeddedPythonBatch::default();
        Machine::new_embedded_python(&spec, Vec::new(), &mut batch).unwrap();
        let oversized_source = vec![b'a'; isolation::source_cap(&spec) + 1];
        let error = Machine::new_embedded_python(&spec, oversized_source, &mut batch)
            .err()
            .expect("source must be bounded even on a hit");
        assert_eq!(error.code, "E_SIZE");
        spec.limits.memory = 1;
        let error = Machine::new_embedded_python(&spec, Vec::new(), &mut batch)
            .err()
            .expect("validate every spec");
        assert_eq!(error.code, "E_CONFIG");
        spec.runtime = Runtime::Wasm;
        let error = Machine::new_embedded_python(&spec, Vec::new(), &mut batch)
            .err()
            .expect("reject non-Python profiles");
        assert_eq!(error.code, "E_IMPORT");
        assert_eq!(batch.translations, 1);
    }

    #[test]
    fn paused_host_call_charges_and_dispatches_once() {
        let wasm = wat::parse_str(LOG).unwrap();
        let machine = Machine::new(&spec(1_000), wasm, Vec::new()).unwrap();
        let turns = Cell::new(0);
        let finished = Cell::new(0);
        let reports = schedule(
            vec![machine],
            |_, _| {
                turns.set(turns.get() + 1);
                false
            },
            |report| {
                assert!(report.error.is_none());
                finished.set(finished.get() + 1);
            },
        );
        assert!(turns.get() >= 2);
        assert_eq!(finished.get(), 1);
        assert_eq!(reports[0].logs.len(), 8192);
        assert!(reports[0].logs.starts_with('A'));
        assert!(reports[0].fuel_used >= 576);
    }

    #[test]
    fn insufficient_host_fuel_does_not_mutate_log() {
        let wasm = wat::parse_str(LOG).unwrap();
        let machine = Machine::new(&spec(100), wasm, Vec::new()).unwrap();
        let reports = schedule(vec![machine], |_, _| false, |_| {});
        assert_eq!(reports[0].error.as_ref().unwrap().code, "E_FUEL");
        assert!(reports[0].logs.is_empty());
        assert!(reports[0].fuel_used <= 100);
    }

    #[test]
    fn start_section_rejected_before_any_guest_code() {
        let wasm =
            wat::parse_str(r#"(module (func $init) (start $init) (func (export "_start")))"#)
                .unwrap();
        match Machine::new(&spec(1_000), wasm, Vec::new()) {
            Ok(_) => panic!("unexpectedly admitted a Wasm start section"),
            Err(e) => assert_eq!(e.code, "E_MODULE"),
        }
    }

    #[test]
    fn invalid_spans_and_short_dest_are_rejected_without_writes() {
        let mut guest = [0; 16];
        assert_eq!(
            copy_to_guest(&mut guest, b"abc", -1, 3, TRANSFER_CAP),
            BAD_ARG
        );
        assert_eq!(
            copy_to_guest(&mut guest, b"abc", 15, 2, TRANSFER_CAP),
            BAD_ARG
        );
        assert_eq!(
            copy_to_guest(&mut guest, b"abc", 2, 2, TRANSFER_CAP),
            NO_CAPACITY
        );
        assert_eq!(copy_to_guest(&mut guest, b"abc", 0, 0, TRANSFER_CAP), 3);
        assert_eq!(guest, [0; 16]);
    }
}
