//! Compare TinyWasm on four fixed local fixtures. This does not provide
//! exact instruction accounting or a sandbox that loads arbitrary modules.
#![forbid(unsafe_code)]

use serde::Serialize;
use std::process::ExitCode;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::time::Instant;
use tinywasm::engine::{Config, FuelPolicy};
use tinywasm::{
    Engine, Error, ExecProgress, FunctionTyped, Module, ModuleInstance, ResourceLimiter,
    StackConfig, Store, Trap, parse_bytes,
};

type Result<T> = std::result::Result<T, &'static str>;
type Instance = (Store, FunctionTyped<(i32, i32), i32>);
const PAGE: usize = 65536;
const MAX_REQUEST: u32 = 20_000_000;
const MAX_RUNS: u32 = 4096;
const MAX_AGGREGATE: u64 = 320_000_000;
const MAX_SLICES: u64 = 262_144;
const HASH_FACTOR: u64 = 1_099_511_628_211;

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "lowercase")]
enum Mode {
    Warm,
    Fresh,
}

struct Options {
    fixture: &'static str,
    bytes: &'static [u8],
    fuel: u32,
    slice: u32,
    runs: u32,
    mode: Mode,
    args: [i32; 2],
    memory_pages: u8,
}

fn fixture(name: &str) -> Result<(&'static str, &'static [u8])> {
    Ok(match name {
        "calibrate" => (
            "calibrate",
            include_bytes!(concat!(env!("OUT_DIR"), "/calibrate.wasm")),
        ),
        "rolling-checksum" => (
            "rolling-checksum",
            include_bytes!(concat!(env!("OUT_DIR"), "/rolling-checksum.wasm")),
        ),
        "state-window" => (
            "state-window",
            include_bytes!(concat!(env!("OUT_DIR"), "/state-window.wasm")),
        ),
        "grow" => (
            "grow",
            include_bytes!(concat!(env!("OUT_DIR"), "/grow.wasm")),
        ),
        _ => return Err("unknown fixture"),
    })
}

fn arg<T: std::str::FromStr>(words: &mut impl Iterator<Item = String>) -> Result<T> {
    words
        .next()
        .ok_or("missing argument")?
        .parse()
        .map_err(|_| "invalid argument")
}

fn options(mut words: impl Iterator<Item = String>) -> Result<Options> {
    let (fixture, bytes) = fixture(&words.next().ok_or("missing fixture")?)?;
    let (mut fuel, mut slice, mut runs, mut mode, mut pages) = (None, None, None, None, None);
    let args = loop {
        match words.next().as_deref() {
            Some("--fuel") if fuel.is_none() => fuel = Some(arg(&mut words)?),
            Some("--slice") if slice.is_none() => slice = Some(arg(&mut words)?),
            Some("--runs") if runs.is_none() => runs = Some(arg(&mut words)?),
            Some("--memory-pages") if pages.is_none() && fixture == "grow" => {
                pages = Some(arg(&mut words)?)
            }
            Some("--mode") if mode.is_none() => {
                mode = Some(match words.next().as_deref() {
                    Some("warm") => Mode::Warm,
                    Some("fresh") => Mode::Fresh,
                    _ => return Err("invalid mode"),
                });
            }
            Some("--") => break [arg(&mut words)?, arg(&mut words)?],
            _ => return Err("invalid or repeated flag; use -- before two signed i32 arguments"),
        }
    };
    if words.next().is_some() {
        return Err("expected exactly two signed i32 arguments");
    }
    let fuel = fuel.unwrap_or(MAX_REQUEST);
    let slice = slice.unwrap_or(fuel);
    let runs = runs.unwrap_or(1);
    let memory_pages = pages.unwrap_or(if fixture == "grow" { 2 } else { 1 });
    if !(1..=MAX_REQUEST).contains(&fuel)
        || !(1..=fuel).contains(&slice)
        || !(1..=MAX_RUNS).contains(&runs)
        || memory_pages > 3
    {
        return Err("fuel, pages, slice or runs outside research limits");
    }
    if u64::from(fuel) * u64::from(runs) > MAX_AGGREGATE
        || u64::from(fuel.div_ceil(slice)) * u64::from(runs) > MAX_SLICES
    {
        return Err("aggregate request or slice count outside research limits");
    }
    Ok(Options {
        fixture,
        bytes,
        fuel,
        slice,
        runs,
        mode: mode.unwrap_or(Mode::Warm),
        args,
        memory_pages,
    })
}

#[derive(Default)]
struct Counts {
    initial_allowed: AtomicU64,
    initial_denied: AtomicU64,
    growth_allowed: AtomicU64,
    growth_denied: AtomicU64,
}

#[derive(Serialize)]
struct LimiterReport {
    initial_allowed: u64,
    initial_denied: u64,
    growth_allowed: u64,
    growth_denied: u64,
}

impl Counts {
    fn snapshot(&self) -> LimiterReport {
        LimiterReport {
            initial_allowed: self.initial_allowed.load(Relaxed),
            initial_denied: self.initial_denied.load(Relaxed),
            growth_allowed: self.growth_allowed.load(Relaxed),
            growth_denied: self.growth_denied.load(Relaxed),
        }
    }
}

struct Limiter {
    bytes: usize,
    counts: Arc<Counts>,
}

impl ResourceLimiter for Limiter {
    fn memory_growing(
        &self,
        current: usize,
        desired: usize,
        _: Option<usize>,
    ) -> tinywasm::Result<bool, Trap> {
        let allow = desired <= self.bytes;
        let counter = match (current == 0, allow) {
            (true, true) => &self.counts.initial_allowed,
            (true, false) => &self.counts.initial_denied,
            (false, true) => &self.counts.growth_allowed,
            (false, false) => &self.counts.growth_denied,
        };
        counter.fetch_add(1, Relaxed);
        Ok(allow)
    }

    fn table_growing(
        &self,
        _: usize,
        desired: usize,
        _: Option<usize>,
    ) -> tinywasm::Result<bool, Trap> {
        Ok(desired <= 2)
    }

    fn gc_growing(&self, _: usize, _: usize, _: Option<usize>) -> tinywasm::Result<bool, Trap> {
        Ok(false)
    }
}

fn engine(pages: u8, counts: Arc<Counts>) -> Engine {
    Engine::new(
        Config::new()
            .with_fuel_policy(FuelPolicy::Weighted)
            .with_value_stack_32(StackConfig::fixed(4096))
            .with_value_stack_64(StackConfig::fixed(128))
            .with_value_stack_128(StackConfig::fixed(128))
            .with_call_stack(StackConfig::fixed(128))
            .with_resource_limiter(Limiter {
                bytes: usize::from(pages) * PAGE,
                counts,
            }),
    )
}

fn initialize(engine: &Engine, module: &Module) -> tinywasm::Result<Instance> {
    let mut store = Store::new(engine.clone());
    let instance = ModuleInstance::instantiate_no_start(&mut store, module, None)?;
    let function = instance.func::<(i32, i32), i32>(&store, "run")?;
    Ok((store, function))
}

#[derive(Default, Serialize)]
struct Timing {
    prepare: u128,
    instantiate_total: u128,
    execute_total: u128,
}

#[derive(Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum Outcome {
    Returned {
        first: i32,
        last: i32,
        checksum: String,
    },
    Trap {
        code: &'static str,
    },
    AdmissionDenied {
        code: &'static str,
    },
    CooperativeBudgetExhausted,
}

enum Step {
    Returned(i32),
    Trap(&'static str),
    CooperativeBudgetExhausted,
}

fn invoke(
    (store, function): &mut Instance,
    args: [i32; 2],
    budget: u32,
    slice: u32,
    requested: &mut u64,
    suspensions: &mut u64,
) -> Result<Step> {
    let mut execution = function
        .call_resumable(store, (args[0], args[1]))
        .map_err(|_| "TinyWasm could not start the fixed fixture call")?;
    let mut not_requested = budget;
    while not_requested != 0 {
        let grant = not_requested.min(slice);
        not_requested -= grant;
        *requested += u64::from(grant);
        match execution.resume_with_fuel(grant) {
            Ok(ExecProgress::Completed(n)) => return Ok(Step::Returned(n)),
            Ok(ExecProgress::Suspended) => *suspensions += 1,
            Err(Error::Trap(trap)) => {
                return Ok(Step::Trap(match trap {
                    Trap::Unreachable => "unreachable",
                    Trap::UninitializedElement { .. } => "indirect_null",
                    _ => "other",
                }));
            }
            Err(_) => return Err("TinyWasm could not execute the fixed fixture"),
        }
    }
    // This releases the suspended handle (and the caller drops its Store).
    // No exact fuel is observable, and a positive grant is not a strict cap
    // on dispatch work in TinyWasm's chunked cooperative execution.
    Ok(Step::CooperativeBudgetExhausted)
}

#[derive(Serialize)]
struct Report {
    schema_version: u32,
    engine: &'static str,
    engine_version: &'static str,
    fixture: &'static str,
    fixture_bytes: usize,
    mode: Mode,
    args: [i32; 2],
    runs_requested: u32,
    runs_completed: u32,
    fuel_unit: &'static str,
    fuel_budget_per_run: u32,
    slice_fuel: u32,
    fuel_used: Option<u64>,
    requested_fuel: u64,
    suspensions: u64,
    memory_pages: u8,
    limiter: LimiterReport,
    outcome: Outcome,
    timing_ns: Timing,
}

fn run(opts: Options) -> Result<Report> {
    let counts = Arc::new(Counts::default());
    let begin = Instant::now();
    let engine = engine(opts.memory_pages, Arc::clone(&counts));
    let prepared = parse_bytes(opts.bytes).map_err(|_| "TinyWasm rejected the fixed fixture")?;
    let mut timing_ns = Timing {
        prepare: begin.elapsed().as_nanos(),
        ..Timing::default()
    };
    let (mut slot, mut terminal, mut first) = (None, None, None);
    let (mut completed, mut last, mut checksum, mut requested_fuel, mut suspensions) =
        (0, 0, 0_u64, 0, 0);
    for _ in 0..opts.runs {
        if slot.is_none() {
            let begin = Instant::now();
            let result = initialize(&engine, &prepared);
            timing_ns.instantiate_total += begin.elapsed().as_nanos();
            match result {
                Ok(state) => slot = Some(state),
                Err(Error::Trap(Trap::OutOfMemory)) if counts.initial_denied.load(Relaxed) > 0 => {
                    terminal = Some(Outcome::AdmissionDenied {
                        code: "initial_memory",
                    });
                    break;
                }
                Err(_) => return Err("TinyWasm could not instantiate the fixed fixture"),
            }
        }
        let instance = slot.as_mut().ok_or("missing fixture Store")?;
        let begin = Instant::now();
        let step = invoke(
            instance,
            opts.args,
            opts.fuel,
            opts.slice,
            &mut requested_fuel,
            &mut suspensions,
        )?;
        timing_ns.execute_total += begin.elapsed().as_nanos();
        match step {
            Step::Returned(n) => {
                first.get_or_insert(n);
                last = n;
                checksum = checksum
                    .wrapping_mul(HASH_FACTOR)
                    .wrapping_add(u64::from(n as u32));
                completed += 1;
            }
            Step::Trap(code) => {
                terminal = Some(Outcome::Trap { code });
                break;
            }
            Step::CooperativeBudgetExhausted => {
                terminal = Some(Outcome::CooperativeBudgetExhausted);
                break;
            }
        }
        if matches!(opts.mode, Mode::Fresh) {
            slot = None;
        }
    }
    drop(slot);
    let outcome = match terminal {
        Some(outcome) => outcome,
        None => Outcome::Returned {
            first: first.ok_or("no fixture result")?,
            last,
            checksum: checksum.to_string(),
        },
    };
    Ok(Report {
        schema_version: 1,
        engine: "tinywasm",
        engine_version: "0.11.0",
        fixture: opts.fixture,
        fixture_bytes: opts.bytes.len(),
        mode: opts.mode,
        args: opts.args,
        runs_requested: opts.runs,
        runs_completed: completed,
        fuel_unit: "tinywasm_requested_cooperative_units",
        fuel_budget_per_run: opts.fuel,
        slice_fuel: opts.slice,
        fuel_used: None,
        requested_fuel,
        suspensions,
        memory_pages: opts.memory_pages,
        limiter: counts.snapshot(),
        outcome,
        timing_ns,
    })
}

fn main() -> ExitCode {
    let result = options(
        std::env::args_os()
            .skip(1)
            .map(|arg| arg.into_string().unwrap_or_default()),
    )
    .and_then(run);
    match result {
        Ok(report) => match serde_json::to_string(&report) {
            Ok(line) => {
                println!("{line}");
                ExitCode::SUCCESS
            }
            Err(_) => ExitCode::FAILURE,
        },
        Err(error) => {
            eprintln!("TinyWasm research: {error}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn module(name: &str) -> Module {
        parse_bytes(fixture(name).unwrap().1).unwrap()
    }
    fn call(state: &mut Instance, args: [i32; 2]) -> i32 {
        let Step::Returned(n) = invoke(state, args, 4096, 4096, &mut 0, &mut 0).unwrap() else {
            panic!("fixture didn't return");
        };
        n
    }

    #[test]
    fn checks_actual_initial_allocation_and_growth_without_discarding_existing_state() {
        let grow = module("grow");
        let c = Arc::new(Counts::default());
        assert!(matches!(
            initialize(&engine(0, Arc::clone(&c)), &grow),
            Err(Error::Trap(Trap::OutOfMemory))
        ));
        assert_eq!(c.snapshot().initial_denied, 1);
        let mut one = initialize(&engine(1, Arc::clone(&c)), &grow).unwrap();
        assert_eq!(call(&mut one, [1, 0]), -1);
        assert_eq!(call(&mut one, [0, 0]), 1);
        let mut two = initialize(&engine(2, Arc::clone(&c)), &grow).unwrap();
        assert_eq!(call(&mut two, [1, 0]), 1);
        assert_eq!(call(&mut two, [1, 0]), -1);
        assert_eq!(call(&mut two, [0, 0]), 2);
        let mut three = initialize(&engine(3, Arc::clone(&c)), &grow).unwrap();
        assert_eq!(call(&mut three, [2, 0]), 1);
        assert_eq!(call(&mut three, [1, 0]), -1);
        assert_eq!(call(&mut three, [0, 0]), 3);
        let observed = c.snapshot();
        assert_eq!(
            (
                observed.initial_allowed,
                observed.growth_allowed,
                observed.growth_denied
            ),
            (3, 2, 2)
        );
    }

    #[test]
    fn resumes_and_abandons_using_cooperative_requests_only() {
        let m = module("rolling-checksum");
        let e = engine(1, Arc::new(Counts::default()));
        let mut a = initialize(&e, &m).unwrap();
        let (mut requests, mut suspensions) = (0, 0);
        assert!(matches!(
            invoke(
                &mut a,
                [12345, 500],
                128,
                128,
                &mut requests,
                &mut suspensions
            )
            .unwrap(),
            Step::CooperativeBudgetExhausted
        ));
        assert_eq!((requests, suspensions), (128, 1));
        drop(a);
        let mut b = initialize(&e, &m).unwrap();
        let (mut requests, mut suspensions) = (0, 0);
        let wanted = call(&mut initialize(&e, &m).unwrap(), [12345, 7]);
        assert!(
            matches!(invoke(&mut b, [12345, 7], 2048, 16, &mut requests, &mut suspensions).unwrap(), Step::Returned(n) if n == wanted)
        );
        assert!(requests <= 2048);
    }

    #[test]
    fn ordinary_null_trap_precedes_state_writes() {
        let m = module("state-window");
        let e = engine(1, Arc::new(Counts::default()));
        let mut one = initialize(&e, &m).unwrap();
        assert!(matches!(
            invoke(&mut one, [3, 1], 4096, 4096, &mut 0, &mut 0).unwrap(),
            Step::Trap("indirect_null")
        ));
        assert_eq!(call(&mut one, [3, 0]), 275);
        assert_eq!(call(&mut one, [3, 0]), 434);
        assert_eq!(call(&mut initialize(&e, &m).unwrap(), [3, 0]), 275);
    }
}
