use toyboxes_inplace_research::{Backend, FuelPlan, Run, Step};

pub(super) fn private_state<B: Backend>() {
    let bytes = include_bytes!(concat!(env!("OUT_DIR"), "/state-window.wasm"));
    let prepared = B::prepare(bytes).unwrap();
    let exec = |store: &mut B::Instance, args, budget, slice| {
        let mut fuel = FuelPlan::new(budget, slice).unwrap();
        B::run(store, args, &mut fuel).unwrap()
    };
    let mut first = B::instantiate(&prepared).unwrap();
    assert!(matches!(
        exec(&mut first, [3, 1], 4096, 7).outcome,
        Step::Trap("indirect_null")
    ));
    let Run { outcome, fuel_used } = exec(&mut first, [3, 0], 4096, 7);
    assert!(matches!(outcome, Step::Returned(275)));
    assert!(fuel_used.is_some_and(|used| (1..=4096).contains(&used)));
    assert!(matches!(
        exec(&mut first, [3, 0], 4096, 4096).outcome,
        Step::Returned(434)
    ));

    let mut abandoned = B::instantiate(&prepared).unwrap();
    assert!(matches!(
        exec(&mut abandoned, [3, 0], 1, 1).outcome,
        Step::FuelExhausted
    ));
    drop(abandoned);
    let mut fresh = B::instantiate(&prepared).unwrap();
    assert!(matches!(
        exec(&mut fresh, [3, 0], 4096, 7).outcome,
        Step::Returned(275)
    ));
}
