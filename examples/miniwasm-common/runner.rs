//! Shared command/report contract for two independent developer executables.
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Instant;

pub const MAX_BYTES: usize = 16 * 1024;
pub const MAX_ARGS: usize = 4;
const MAX_FUEL: u64 = 500_000_000;
const MAX_RUNS: u32 = 10_000;
const MAX_REQUESTED_FUEL: u64 = 2_000_000_000;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Int {
    I32,
    I64,
}

impl Int {
    fn label(self) -> &'static str {
        match self {
            Self::I32 => "i32",
            Self::I64 => "i64",
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Value {
    I32(i32),
    I64(i64),
}

impl Value {
    fn parts(self) -> (Int, i64) {
        match self {
            Self::I32(n) => (Int::I32, i64::from(n)),
            Self::I64(n) => (Int::I64, n),
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Outcome {
    Returned(Value),
    Trap(&'static str),
    FuelExhausted,
}

impl Outcome {
    fn json(&self, out: &mut impl Write) -> io::Result<()> {
        match self {
            Self::Returned(value) => {
                let (ty, n) = value.parts();
                write!(
                    out,
                    r#"{{"kind":"returned","type":"{}","value":"{n}"}}"#,
                    ty.label()
                )
            }
            Self::Trap(reason) => write!(out, r#"{{"kind":"trap","reason":"{reason}"}}"#),
            Self::FuelExhausted => out.write_all(br#"{"kind":"fuel_exhausted"}"#),
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Failure {
    pub stage: &'static str,
    pub code: &'static str,
}

pub fn failure(stage: &'static str, code: &'static str) -> Failure {
    Failure { stage, code }
}

pub struct Opts {
    pub module: PathBuf,
    pub fuel: u64,
    pub runs: u32,
    args: Vec<String>,
}

impl Opts {
    pub fn arguments(&self, signature: &[Int]) -> Result<Vec<Value>, Failure> {
        if signature.len() != self.args.len() {
            return Err(failure("arguments", "argument_count"));
        }
        self.args
            .iter()
            .zip(signature)
            .map(|(arg, kind)| {
                let bad = || failure("arguments", "argument_range_or_type");
                let digits = arg.strip_prefix('-').unwrap_or(arg);
                if digits.is_empty() || !digits.bytes().all(|byte| byte.is_ascii_digit()) {
                    return Err(bad());
                }
                match kind {
                    Int::I32 => arg.parse().map(Value::I32).map_err(|_| bad()),
                    Int::I64 => arg.parse().map(Value::I64).map_err(|_| bad()),
                }
            })
            .collect()
    }
}

fn parse() -> Result<Opts, Failure> {
    let invalid = || failure("arguments", "usage");
    let mut argv = std::env::args_os().skip(1);
    let module = PathBuf::from(argv.next().ok_or_else(invalid)?);
    let mut fuel = None;
    let mut runs = None;
    loop {
        let label = argv.next().ok_or_else(invalid)?;
        if label == "--" {
            break;
        }
        let raw = argv.next().ok_or_else(invalid)?;
        let raw = raw.to_str().ok_or_else(invalid)?;
        if !raw.bytes().all(|b| b.is_ascii_digit()) {
            return Err(invalid());
        }
        match label.to_str() {
            Some("--fuel") if fuel.is_none() => fuel = raw.parse::<u64>().ok(),
            Some("--runs") if runs.is_none() => runs = raw.parse::<u32>().ok(),
            _ => return Err(invalid()),
        }
        if label == "--fuel" && fuel.is_none() || label == "--runs" && runs.is_none() {
            return Err(invalid());
        }
    }
    let fuel = fuel
        .filter(|value| (1..=MAX_FUEL).contains(value))
        .ok_or_else(invalid)?;
    let runs = runs
        .filter(|value| (1..=MAX_RUNS).contains(value))
        .ok_or_else(invalid)?;
    if fuel * u64::from(runs) > MAX_REQUESTED_FUEL {
        return Err(failure("arguments", "total_fuel_limit"));
    }
    let args = argv
        .take(MAX_ARGS + 1)
        .map(|s| s.into_string().map_err(|_| invalid()))
        .collect::<Result<Vec<_>, _>>()?;
    if args.len() > MAX_ARGS || args.iter().any(|arg| arg.len() > 21) {
        return Err(failure("arguments", "argument_limit"));
    }
    Ok(Opts {
        module,
        fuel,
        runs,
        args,
    })
}

pub fn read(path: &Path) -> Result<Vec<u8>, Failure> {
    let io_error = |_| failure("input", "read");
    let meta = fs::symlink_metadata(path).map_err(io_error)?;
    if !meta.is_file() {
        return Err(failure("input", "not_regular_file"));
    }
    let mut input = Vec::new();
    File::open(path)
        .map_err(io_error)?
        .take((MAX_BYTES + 1) as u64)
        .read_to_end(&mut input)
        .map_err(io_error)?;
    if input.is_empty() || input.len() > MAX_BYTES {
        return Err(failure("input", "module_size"));
    }
    Ok(input)
}

pub struct Once {
    pub outcome: Outcome,
    pub used: u64,
    pub state_ns: u128,
    pub execute_ns: u128,
}

pub struct Ready<'a> {
    pub opts: &'a Opts,
    pub signature: &'a [Int],
    pub args: &'a [Value],
    pub result: Int,
    pub input_bytes: usize,
    pub prepare_ns: u128,
}

pub struct Report {
    input_bytes: usize,
    parameters: Vec<Int>,
    args: Vec<Value>,
    result: Int,
    fuel: u64,
    runs: u32,
    outcome: Outcome,
    used_per_run: u64,
    prepare_ns: u128,
    state_ns: u128,
    execute_ns: u128,
    iterations_ns: u128,
}

pub fn measure(
    ready: Ready<'_>,
    mut once: impl FnMut() -> Result<Once, Failure>,
) -> Result<Report, Failure> {
    let start = Instant::now();
    let initial = once()?;
    if initial.used > ready.opts.fuel {
        return Err(failure("execute", "fuel_accounting"));
    }
    if let Outcome::Returned(value) = initial.outcome
        && value.parts().0 != ready.result
    {
        return Err(failure("execute", "result_type"));
    }
    let (mut state_ns, mut execute_ns) = (initial.state_ns, initial.execute_ns);
    for _ in 1..ready.opts.runs {
        let sample = once()?;
        if sample.outcome != initial.outcome || sample.used != initial.used {
            return Err(failure("execute", "inconsistent_iteration"));
        }
        state_ns += sample.state_ns;
        execute_ns += sample.execute_ns;
    }
    Ok(Report {
        input_bytes: ready.input_bytes,
        parameters: ready.signature.to_vec(),
        args: ready.args.to_vec(),
        result: ready.result,
        fuel: ready.opts.fuel,
        runs: ready.opts.runs,
        outcome: initial.outcome,
        used_per_run: initial.used,
        prepare_ns: ready.prepare_ns,
        state_ns,
        execute_ns,
        iterations_ns: start.elapsed().as_nanos(),
    })
}

impl Report {
    fn json(&self, out: &mut impl Write, engine: &str, fuel_unit: &str) -> io::Result<()> {
        write!(
            out,
            r#"{{"schema_version":1,"ok":true,"engine":"{engine}","fuel_unit":"{fuel_unit}","input_bytes":{},"parameter_types":["#,
            self.input_bytes,
        )?;
        for (index, kind) in self.parameters.iter().enumerate() {
            let comma = if index == 0 { "" } else { "," };
            write!(out, "{comma}\"{}\"", kind.label())?;
        }
        write!(out, r#"],"arguments":["#)?;
        for (index, value) in self.args.iter().enumerate() {
            let comma = if index == 0 { "" } else { "," };
            let number = value.parts().1;
            write!(out, "{comma}\"{number}\"")?;
        }
        write!(
            out,
            r#"],"result_type":"{}","runs":{},"fuel_budget_per_run":{},"fuel_used_per_run":{},"outcome":"#,
            self.result.label(),
            self.runs,
            self.fuel,
            self.used_per_run,
        )?;
        self.outcome.json(out)?;
        writeln!(
            out,
            r#","timing_ns":{{"prepare":{},"instantiate_total":{},"execute_total":{},"iterations_total":{}}}}}"#,
            self.prepare_ns, self.state_ns, self.execute_ns, self.iterations_ns,
        )
    }
}

pub fn main_for(
    engine: &'static str,
    fuel_unit: &'static str,
    execute: impl FnOnce(Opts) -> Result<Report, Failure>,
) -> ExitCode {
    let mut out = io::stdout().lock();
    let command = parse().and_then(execute);
    let (status, written) = match command {
        // Guest returns, arithmetic traps and fuel exhaustion are completed
        // experiment observations. CLI or admission failure is different.
        Ok(report) => (ExitCode::SUCCESS, report.json(&mut out, engine, fuel_unit)),
        Err(error) => {
            let status = if error.stage == "arguments" {
                ExitCode::from(2)
            } else {
                ExitCode::FAILURE
            };
            let printed = writeln!(
                out,
                r#"{{"schema_version":1,"ok":false,"engine":"{engine}","error":{{"stage":"{}","code":"{}"}}}}"#,
                error.stage, error.code,
            );
            (status, printed)
        }
    };
    if written.and_then(|()| out.flush()).is_err() {
        ExitCode::FAILURE
    } else {
        status
    }
}
