#![forbid(unsafe_code)]

use dlr_wasm_interpreter::{
    Config, FuncAddr, Module, NumType, RuntimeError, TrapError, ValType, decode_and_validate,
};
use dlr_wasm_interpreter_checked::{Store, Stored, StoredRunState, StoredValue};
use std::process::ExitCode;
use toyboxes_inplace_research::{Backend, FuelPlan, Result, Run, Step, main_for};

struct Dlr;
struct Policy;
impl Config for Policy {
    const MAX_VALUE_STACK_SIZE: usize = 4096;
    const MAX_CALL_STACK_SIZE: usize = 128;

    // Include a nonzero cost for variable-cost memory/table operations.
    // Our fixed state fixture copies exactly eight bytes, never grows.
    #[inline(always)]
    fn get_cost_per_element(_: u8) -> u64 {
        1
    }
    #[inline(always)]
    fn get_fc_extension_cost_per_element(_: u32) -> u64 {
        1
    }
}

impl Backend for Dlr {
    const NAME: &'static str = "dlr";
    const VERSION: &'static str = "0.2.0";
    const FUEL_UNIT: &'static str = "dlr_cost_unit";
    type Prepared = Module<'static>;
    type Instance = (Store<'static, Policy>, Stored<FuncAddr>);

    fn prepare(bytes: &'static [u8]) -> Result<Self::Prepared> {
        decode_and_validate(bytes, &mut ()).map_err(|_| "DLR rejected the fixture")
    }

    fn instantiate(module: &Self::Prepared) -> Result<Self::Instance> {
        let mut store = Store::new(Policy);
        // The fixture has no imports or start function; set fuel explicitly
        // nonetheless, and do not treat initialization allocations as fuel.
        let created = store
            .module_instantiate(module, Vec::new(), Some(0))
            .map_err(|_| "DLR could not instantiate the fixture")?;
        let function = store
            .instance_export(created.module_addr, "run")
            .map_err(|_| "DLR could not find run")?
            .as_func()
            .ok_or("DLR run is not a function")?;
        let ty = store.func_type(function);
        let i32_ty = ValType::NumType(NumType::I32);
        if ty.params.valtypes != [i32_ty; 2] || ty.returns.valtypes != [i32_ty] {
            return Err("DLR invalid run signature");
        }
        Ok((store, function))
    }

    fn run(
        (store, function): &mut Self::Instance,
        args: [i32; 2],
        fuel: &mut FuelPlan,
    ) -> Result<Run> {
        let mut result = store.invoke(
            *function,
            args.into_iter()
                .map(|n| StoredValue::I32(n as u32))
                .collect(),
            Some(fuel.initial()),
        );
        loop {
            match result {
                Ok(StoredRunState::Finished {
                    values,
                    maybe_remaining_fuel,
                }) => {
                    let [StoredValue::I32(n)] = values.as_slice() else {
                        return Err("DLR invalid result type");
                    };
                    let remaining = maybe_remaining_fuel.ok_or("DLR lost its fuel account")?;
                    return Ok(Run {
                        outcome: Step::Returned(*n as i32),
                        fuel_used: Some(fuel.used(remaining)?),
                    });
                }
                Ok(StoredRunState::Resumable {
                    mut resumable,
                    required_fuel,
                }) => {
                    let left = resumable
                        .fuel()
                        .ok_or("DLR lost its suspended fuel account")?;
                    let deficit = required_fuel
                        .ok_or("DLR suspended without fuel deficit")?
                        .get();
                    match fuel.refill(left, deficit)? {
                        Some(n) => *resumable.fuel_mut() = Some(n),
                        None => {
                            return Ok(Run {
                                outcome: Step::FuelExhausted,
                                fuel_used: Some(fuel.used(left)?),
                            });
                        }
                    }
                    result = store.resume_wasm(resumable);
                }
                Ok(StoredRunState::HostCalled { .. }) => return Err("unexpected DLR host call"),
                Err(RuntimeError::Trap(trap)) => {
                    return Ok(Run {
                        outcome: Step::Trap(match trap {
                            TrapError::ReachedUnreachable => "unreachable",
                            TrapError::IndirectCallNullFuncRef
                            | TrapError::UninitializedElement => "indirect_null",
                            _ => "other",
                        }),
                        // The checked API does not return remaining fuel on this path.
                        fuel_used: None,
                    });
                }
                Err(_) => return Err("DLR fixture execution failed"),
            }
        }
    }
}

fn main() -> ExitCode {
    main_for::<Dlr>()
}

#[cfg(test)]
#[path = "../lifecycle_test.rs"]
mod test_protocol;

#[cfg(test)]
#[test]
fn fixture_abandonment_and_private_state() {
    test_protocol::private_state::<Dlr>();
}
