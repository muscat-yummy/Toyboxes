//! Harness for three reviewed, compiled-in WebAssembly fixtures only.
//! Not a sandbox API, untrusted-module loader, or ToyBoxes production engine.
#![forbid(unsafe_code)]

use serde::Serialize;
use std::process::ExitCode;
use std::time::Instant;

pub type Result<T> = std::result::Result<T, &'static str>;
const MAX_FUEL: u64 = 20_000_000;
const MAX_TOTAL_FUEL: u64 = 320_000_000;
const MAX_RUNS: u32 = 4096;
const MAX_CHUNKS: u64 = 262_144;
const HASH_FACTOR: u64 = 1_099_511_628_211;

#[derive(Clone, Copy)]
struct Fixture {
    name: &'static str,
    bytes: &'static [u8],
}

fn fixture(name: &str) -> Result<Fixture> {
    let name = match name {
        "calibrate" => "calibrate",
        "rolling-checksum" => "rolling-checksum",
        "state-window" => "state-window",
        _ => return Err("unknown fixture"),
    };
    let bytes: &[u8] = match name {
        "calibrate" => include_bytes!(concat!(env!("OUT_DIR"), "/calibrate.wasm")),
        "rolling-checksum" => include_bytes!(concat!(env!("OUT_DIR"), "/rolling-checksum.wasm")),
        "state-window" => include_bytes!(concat!(env!("OUT_DIR"), "/state-window.wasm")),
        _ => return Err("unknown fixture"),
    };
    Ok(Fixture { name, bytes })
}

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "lowercase")]
enum Mode {
    Warm,
    Fresh,
}

struct Options {
    fixture: Fixture,
    fuel: u64,
    slice: u64,
    runs: u32,
    mode: Mode,
    args: [i32; 2],
}

fn arg<T: std::str::FromStr>(words: &mut impl Iterator<Item = String>) -> Result<T> {
    words
        .next()
        .ok_or("missing argument")?
        .parse()
        .map_err(|_| "invalid argument")
}

fn options(mut words: impl Iterator<Item = String>) -> Result<Options> {
    let fixture = fixture(&words.next().ok_or("missing fixture")?)?;
    let mut fuel = None;
    let mut slice = None;
    let mut runs = None;
    let mut mode = None;
    let args = loop {
        match words.next().as_deref() {
            Some("--fuel") if fuel.is_none() => fuel = Some(arg(&mut words)?),
            Some("--slice") if slice.is_none() => slice = Some(arg(&mut words)?),
            Some("--runs") if runs.is_none() => runs = Some(arg(&mut words)?),
            Some("--mode") if mode.is_none() => {
                mode = Some(match words.next().as_deref() {
                    Some("fresh") => Mode::Fresh,
                    Some("warm") => Mode::Warm,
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
    let fuel = fuel.unwrap_or(MAX_FUEL);
    let slice = slice.unwrap_or(fuel);
    let runs = runs.unwrap_or(1);
    if !(1..=MAX_FUEL).contains(&fuel)
        || !(1..=fuel).contains(&slice)
        || !(1..=MAX_RUNS).contains(&runs)
    {
        return Err("fuel, slice or runs outside research limits");
    }
    if fuel * u64::from(runs) > MAX_TOTAL_FUEL
        || fuel.div_ceil(slice) * u64::from(runs) > MAX_CHUNKS
    {
        return Err("aggregate fuel or resume count outside research limits");
    }
    Ok(Options {
        fixture,
        fuel,
        slice,
        runs,
        mode: mode.unwrap_or(Mode::Warm),
        args,
    })
}

/// Meter against actual grants rather than estimates of engine cost. A
/// resume may combine neighboring slices to cover one indivisible operation.
pub struct FuelPlan {
    limit: u64,
    slice: u64,
    issued: u64,
    suspensions: u64,
}

impl FuelPlan {
    pub fn new(limit: u64, slice: u64) -> Result<Self> {
        if !(1..=MAX_FUEL).contains(&limit) || !(1..=limit).contains(&slice) {
            return Err("invalid fuel plan");
        }
        Ok(Self {
            limit,
            slice,
            issued: slice,
            suspensions: 0,
        })
    }

    pub fn initial(&self) -> u64 {
        self.issued
    }

    pub fn used(&self, left: u64) -> Result<u64> {
        self.issued.checked_sub(left).ok_or("engine produced fuel")
    }

    pub fn refill(&mut self, left: u64, deficit: u64) -> Result<Option<u64>> {
        self.used(left)?;
        if deficit == 0 {
            return Err("resumable did not report a fuel deficit");
        }
        self.suspensions += 1;
        let available = self.limit - self.issued;
        if deficit > available {
            return Ok(None);
        }
        let amount = self.slice.max(deficit).min(available);
        self.issued += amount;
        Ok(Some(left + amount))
    }
}

pub enum Step {
    Returned(i32),
    Trap(&'static str),
    FuelExhausted,
}

pub struct Run {
    pub outcome: Step,
    pub fuel_used: Option<u64>,
}

pub trait Backend {
    const NAME: &'static str;
    const VERSION: &'static str;
    const FUEL_UNIT: &'static str;
    type Prepared;
    type Instance;
    fn prepare(bytes: &'static [u8]) -> Result<Self::Prepared>;
    fn instantiate(prepared: &Self::Prepared) -> Result<Self::Instance>;
    fn run(instance: &mut Self::Instance, args: [i32; 2], fuel: &mut FuelPlan) -> Result<Run>;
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
    FuelExhausted,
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
    fuel_budget_per_run: u64,
    slice_fuel: u64,
    fuel_used: Option<u64>,
    suspensions: u64,
    outcome: Outcome,
    timing_ns: Timing,
}

#[derive(Default, Serialize)]
struct Timing {
    prepare: u128,
    instantiate_total: u128,
    execute_total: u128,
}

fn run<B: Backend>(opts: Options) -> Result<Report> {
    let begin = Instant::now();
    let prepared = B::prepare(opts.fixture.bytes)?;
    let mut timing_ns = Timing {
        prepare: begin.elapsed().as_nanos(),
        ..Timing::default()
    };
    let mut slot = None;
    let mut first = None;
    let mut last = 0;
    let mut checksum = 0_u64;
    let mut completed = 0;
    let mut known_used = Some(0_u64);
    let mut suspensions = 0;
    let mut terminal = None;
    for _ in 0..opts.runs {
        if slot.is_none() {
            let begin = Instant::now();
            slot = Some(B::instantiate(&prepared)?);
            timing_ns.instantiate_total += begin.elapsed().as_nanos();
        }
        let state = slot.as_mut().ok_or("missing fixture instance")?;
        let mut fuel = FuelPlan::new(opts.fuel, opts.slice)?;
        let begin = Instant::now();
        let execution = B::run(state, opts.args, &mut fuel)?;
        timing_ns.execute_total += begin.elapsed().as_nanos();
        if execution.fuel_used.is_some_and(|used| used > fuel.issued) {
            return Err("engine fuel exceeded issued grants");
        }
        known_used = known_used
            .zip(execution.fuel_used)
            .map(|(acc, used)| acc + used);
        suspensions += fuel.suspensions;
        if matches!(opts.mode, Mode::Fresh) {
            slot = None;
        }
        match execution.outcome {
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
            Step::FuelExhausted => {
                terminal = Some(Outcome::FuelExhausted);
                break;
            }
        }
    }
    let outcome = match terminal {
        Some(terminal) => terminal,
        None => Outcome::Returned {
            first: first.ok_or("missing completed fixture result")?,
            last,
            checksum: checksum.to_string(),
        },
    };
    Ok(Report {
        schema_version: 1,
        engine: B::NAME,
        engine_version: B::VERSION,
        fixture: opts.fixture.name,
        fixture_bytes: opts.fixture.bytes.len(),
        mode: opts.mode,
        args: opts.args,
        runs_requested: opts.runs,
        runs_completed: completed,
        fuel_unit: B::FUEL_UNIT,
        fuel_budget_per_run: opts.fuel,
        slice_fuel: opts.slice,
        fuel_used: known_used,
        suspensions,
        outcome,
        timing_ns,
    })
}

pub fn main_for<B: Backend>() -> ExitCode {
    let result = options(
        std::env::args_os()
            .skip(1)
            .map(|arg| arg.into_string().unwrap_or_default()),
    )
    .and_then(run::<B>);
    match result {
        Ok(report) => match serde_json::to_string(&report) {
            Ok(line) => {
                println!("{line}");
                ExitCode::SUCCESS
            }
            Err(_) => ExitCode::FAILURE,
        },
        Err(error) => {
            eprintln!("in-place research: {error}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finite_carry_and_no_extra_lifetime_fuel() {
        let mut plan = FuelPlan {
            limit: 11,
            slice: 2,
            issued: 2,
            suspensions: 0,
        };
        assert_eq!(plan.refill(1, 3).unwrap(), Some(4));
        assert_eq!(plan.used(4).unwrap(), 1);
        assert_eq!(plan.refill(0, 7).unwrap(), None);
        assert_eq!(plan.refill(0, 1).unwrap(), Some(2));
        assert!(plan.refill(0, 0).is_err());
        assert!(plan.used(8).is_err());
    }

    #[test]
    fn only_fixed_fixtures_and_bounded_runs() {
        fn check(args: &[&str]) -> Result<Options> {
            options(args.iter().copied().map(str::to_owned))
        }
        assert!(check(&["calibrate", "--", "-1", "5"]).is_ok());
        assert!(check(&["cool.wasm", "--", "1", "5"]).is_err());
        assert!(check(&["calibrate", "--runs", "0", "--", "1", "5"]).is_err());
        assert!(check(&["calibrate", "--slice", "1", "--", "1", "5"]).is_err());
    }
}
