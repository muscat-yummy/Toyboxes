//! Independent Wasmi reference for reviewed, finite integer-only fixtures.
//! Not the ToyBoxes runtime or a sandbox for arbitrary downloads.
#![forbid(unsafe_code)]

#[path = "../miniwasm-common/runner.rs"]
mod runner;

use runner::{Failure, Int, Once, Opts, Outcome, Ready, Report, Value, failure};
use std::hint::black_box;
use std::process::ExitCode;
use std::time::Instant;
use wasmi::{
    CompilationMode, Config, EnforcedLimits, Engine, ExternType, Linker, Module, Store,
    StoreLimits, StoreLimitsBuilder, TrapCode, Val, ValType,
};
use wasmparser::{Encoding, Parser, Payload};

fn check_fixture(input: &[u8]) -> Result<(), Failure> {
    let refused = || failure("prepare", "unsupported_fixture");
    // Keep this gate independent of the MiniWasm decoder. The reference
    // executes only a single pure function with no external namespace.
    for entry in Parser::new(0).parse_all(input) {
        let item = entry.map_err(|_| failure("prepare", "invalid_module"))?;
        match item {
            Payload::Version {
                num: 1,
                encoding: Encoding::Module,
                ..
            }
            | Payload::CodeSectionStart { count: 1, .. }
            | Payload::CodeSectionEntry(_)
            | Payload::End(_) => (),
            Payload::TypeSection(section) if section.count() == 1 => (),
            Payload::FunctionSection(section) if section.count() == 1 => (),
            Payload::ExportSection(section) if section.count() == 1 => (),
            _ => return Err(refused()),
        }
    }
    Ok(())
}

fn ty(kind: ValType) -> Result<Int, Failure> {
    match kind {
        ValType::I32 => Ok(Int::I32),
        ValType::I64 => Ok(Int::I64),
        _ => Err(failure("prepare", "noninteger_signature")),
    }
}

fn run(opts: Opts) -> Result<Report, Failure> {
    let input = runner::read(&opts.module)?;
    let prepare = Instant::now();
    check_fixture(&input)?;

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
        .set_min_stack_height(1024)
        .set_max_stack_height(64 * 1024)
        .set_max_recursion_depth(32)
        .set_max_cached_stacks(0);
    let engine = Engine::new(&config);
    let module =
        Module::new(&engine, input.as_slice()).map_err(|_| failure("prepare", "invalid_module"))?;
    if module.imports().len() != 0 || module.exports().count() != 1 {
        return Err(failure("prepare", "unsupported_fixture"));
    }
    let Some(ExternType::Func(signature)) = module.get_export("run") else {
        return Err(failure("prepare", "run_export"));
    };
    if signature.params().len() > runner::MAX_ARGS || signature.results().len() != 1 {
        return Err(failure("prepare", "signature_limit"));
    }
    let result = ty(signature.results()[0])?;
    let signature = signature
        .params()
        .iter()
        .copied()
        .map(ty)
        .collect::<Result<Vec<_>, _>>()?;
    let linker = Linker::<StoreLimits>::new(&engine);
    let prepare_ns = prepare.elapsed().as_nanos();

    let args = opts.arguments(&signature)?;
    let reference_args = args
        .iter()
        .map(|value| match value {
            Value::I32(n) => Val::I32(*n),
            Value::I64(n) => Val::I64(*n),
        })
        .collect::<Vec<_>>();
    let limits = StoreLimitsBuilder::new()
        .memory_size(0)
        .memories(0)
        .tables(0)
        .instances(1)
        .build();

    runner::measure(
        Ready {
            opts: &opts,
            signature: &signature,
            args: &args,
            result,
            input_bytes: input.len(),
            prepare_ns,
        },
        || {
            let state = Instant::now();
            let mut store = Store::new(&engine, limits.clone());
            store.limiter(|limits| limits);
            let instance = linker
                .instantiate_and_start(&mut store, &module)
                .map_err(|_| failure("instantiate", "reference_refused"))?;
            let func = instance
                .get_func(&store, "run")
                .ok_or_else(|| failure("instantiate", "run_export"))?;
            store
                .set_fuel(opts.fuel)
                .map_err(|_| failure("instantiate", "reference_fuel"))?;
            let mut output = [match result {
                Int::I32 => Val::I32(0),
                Int::I64 => Val::I64(0),
            }];
            let state_ns = state.elapsed().as_nanos();
            let execution = Instant::now();
            let status = black_box(func).call(&mut store, black_box(&reference_args), &mut output);
            let execute_ns = execution.elapsed().as_nanos();
            let remaining = store
                .get_fuel()
                .map_err(|_| failure("execute", "reference_fuel"))?;
            let used = opts
                .fuel
                .checked_sub(remaining)
                .ok_or_else(|| failure("execute", "fuel_accounting"))?;
            let outcome = match status {
                Ok(()) => match output[0] {
                    Val::I32(n) => Outcome::Returned(Value::I32(n)),
                    Val::I64(n) => Outcome::Returned(Value::I64(n)),
                    _ => return Err(failure("execute", "reference_result_type")),
                },
                Err(error) => match error.as_trap_code() {
                    Some(TrapCode::OutOfFuel) => Outcome::FuelExhausted,
                    Some(TrapCode::IntegerDivisionByZero) => Outcome::Trap("divide_by_zero"),
                    Some(TrapCode::IntegerOverflow) => Outcome::Trap("integer_overflow"),
                    Some(TrapCode::UnreachableCodeReached) => Outcome::Trap("unreachable"),
                    _ => return Err(failure("execute", "reference_unexpected_trap")),
                },
            };
            Ok(Once {
                outcome: black_box(outcome),
                used,
                state_ns,
                execute_ns,
            })
        },
    )
}

fn main() -> ExitCode {
    runner::main_for("wasmi", "wasmi_cost_unit", run)
}
