#![forbid(unsafe_code)]

use std::process::ExitCode;
use toyboxes_inplace_research::{Backend, FuelPlan, Result, Run, Step, main_for};
use wasmi::{
    CompilationMode, Config, EnforcedLimits, Engine, Linker, Module, Store, StoreLimits,
    StoreLimitsBuilder, TrapCode, TypedFunc, TypedResumableCall,
};

struct Reference;
type Export = TypedFunc<(i32, i32), i32>;

impl Backend for Reference {
    const NAME: &'static str = "wasmi";
    const VERSION: &'static str = "2.0.6";
    const FUEL_UNIT: &'static str = "wasmi_cost_unit";
    type Prepared = Module;
    type Instance = (Store<StoreLimits>, Export);

    fn prepare(bytes: &'static [u8]) -> Result<Self::Prepared> {
        let mut config = Config::default();
        config
            .compilation_mode(CompilationMode::Eager)
            .consume_fuel(true)
            .allow_start_fn(false)
            .ignore_custom_sections(true)
            .enforced_limits(EnforcedLimits::strict())
            .set_min_stack_height(4096)
            .set_max_stack_height(32 * 1024)
            .set_max_recursion_depth(128)
            .set_max_cached_stacks(0);
        let engine = Engine::new(&config);
        Module::new(&engine, bytes).map_err(|_| "Wasmi rejected the fixture")
    }

    fn instantiate(module: &Self::Prepared) -> Result<Self::Instance> {
        let engine = module.engine();
        let mut store = Store::new(
            engine,
            StoreLimitsBuilder::new()
                .memory_size(65536)
                .memories(1)
                .tables(1)
                .table_elements(2)
                .instances(1)
                .build(),
        );
        store.limiter(|limits| limits);
        let linker = Linker::new(engine);
        let instance = linker
            .instantiate_and_start(&mut store, module)
            .map_err(|_| "Wasmi could not instantiate the fixture")?;
        let function = instance
            .get_typed_func(&store, "run")
            .map_err(|_| "Wasmi invalid run signature")?;
        Ok((store, function))
    }

    fn run(
        (store, function): &mut Self::Instance,
        args: [i32; 2],
        fuel: &mut FuelPlan,
    ) -> Result<Run> {
        store
            .set_fuel(fuel.initial())
            .map_err(|_| "Wasmi did not accept fuel")?;
        let mut result = function.call_resumable(&mut *store, (args[0], args[1]));
        loop {
            let left = store
                .get_fuel()
                .map_err(|_| "Wasmi lost its fuel account")?;
            match result {
                Ok(TypedResumableCall::Finished(n)) => {
                    return Ok(Run {
                        outcome: Step::Returned(n),
                        fuel_used: Some(fuel.used(left)?),
                    });
                }
                Ok(TypedResumableCall::OutOfFuel(wait)) => {
                    let deficit = wait
                        .required_fuel()
                        .checked_sub(left)
                        .ok_or("Wasmi invalid required fuel")?;
                    match fuel.refill(left, deficit)? {
                        Some(n) => store
                            .set_fuel(n)
                            .map_err(|_| "Wasmi could not refill fuel")?,
                        None => {
                            return Ok(Run {
                                outcome: Step::FuelExhausted,
                                fuel_used: Some(fuel.used(left)?),
                            });
                        }
                    }
                    result = wait.resume(&mut *store);
                }
                Ok(TypedResumableCall::HostTrap(_)) => return Err("unexpected Wasmi host call"),
                Err(error) => {
                    let code = match error.as_trap_code() {
                        Some(TrapCode::UnreachableCodeReached) => "unreachable",
                        Some(TrapCode::IndirectCallToNull) => "indirect_null",
                        Some(_) => "other",
                        None => return Err("Wasmi fixture execution failed"),
                    };
                    return Ok(Run {
                        outcome: Step::Trap(code),
                        fuel_used: Some(fuel.used(left)?),
                    });
                }
            }
        }
    }
}

fn main() -> ExitCode {
    main_for::<Reference>()
}

#[cfg(test)]
#[path = "../lifecycle_test.rs"]
mod test_protocol;

#[cfg(test)]
#[test]
fn fixture_abandonment_and_private_state() {
    test_protocol::private_state::<Reference>();
}
