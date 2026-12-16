//! Experimental evaluator for a tiny audited Wasm fixture profile.
//! Not the ToyBoxes runtime, a general interpreter or a sandbox for downloads.
#![forbid(unsafe_code)]

#[cfg(test)]
mod conformance;
mod decode;
mod ir;
#[path = "../miniwasm-common/runner.rs"]
mod runner;
mod vm;

use ir::{IntType, Value as VmValue};
use runner::{Failure, Int, Once, Opts, Outcome, Ready, Report, Value, failure};
use std::hint::black_box;
use std::process::ExitCode;
use std::time::Instant;
use vm::{Slice, Trap, Vm};

fn ty(kind: IntType) -> Int {
    match kind {
        IntType::I32 => Int::I32,
        IntType::I64 => Int::I64,
    }
}

fn run(opts: Opts) -> Result<Report, Failure> {
    let input = runner::read(&opts.module)?;
    let prepare = Instant::now();
    let program = decode::decode(&input).map_err(|error| {
        let code = match error {
            decode::DecodeError::Limit => "miniwasm_limit",
            decode::DecodeError::Unsupported => "miniwasm_unsupported",
            decode::DecodeError::Invalid => "invalid_module",
        };
        failure("prepare", code)
    })?;
    let signature = program
        .locals
        .get(..usize::from(program.param_count))
        .ok_or_else(|| failure("prepare", "ir_signature"))?
        .iter()
        .copied()
        .map(ty)
        .collect::<Vec<_>>();
    let result = ty(program.result);
    let prepare_ns = prepare.elapsed().as_nanos();

    let args = opts.arguments(&signature)?;
    let vm_args = args
        .iter()
        .map(|value| match value {
            Value::I32(n) => VmValue::I32(*n),
            Value::I64(n) => VmValue::I64(*n),
        })
        .collect::<Vec<_>>();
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
            let mut vm = Vm::new(&program, black_box(&vm_args))
                .map_err(|_| failure("instantiate", "vm_refused"))?;
            let state_ns = state.elapsed().as_nanos();
            let execution = Instant::now();
            let status = black_box(&mut vm).advance(black_box(opts.fuel));
            let execute_ns = execution.elapsed().as_nanos();
            let (used, outcome) = match status {
                Slice::Returned { used, value } => {
                    let output = match value {
                        VmValue::I32(n) => Value::I32(n),
                        VmValue::I64(n) => Value::I64(n),
                    };
                    (used, Outcome::Returned(output))
                }
                Slice::Yielded { used } => (used, Outcome::FuelExhausted),
                Slice::Trapped { used, reason } => {
                    let label = match reason {
                        Trap::DivideByZero => "divide_by_zero",
                        Trap::IntegerOverflow => "integer_overflow",
                        Trap::Unreachable => "unreachable",
                        Trap::InvalidArguments | Trap::Internal => {
                            return Err(failure("execute", "vm_invariant"));
                        }
                    };
                    (used, Outcome::Trap(label))
                }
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
    runner::main_for("miniwasm", "miniwasm_ir_step", run)
}
