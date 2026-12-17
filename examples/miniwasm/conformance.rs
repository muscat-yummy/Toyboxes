//! Independent typed-result conformance on small, benign Wasm modules.
//! These are regression fixtures for the example, not a sandbox audit.

use super::{
    decode::{DecodeError, decode},
    ir::{Program, Value},
    vm::{Slice, Trap, Vm},
};
use wasmi::{Config, Engine, Linker, Module, Store, TrapCode, Val};

const LIMIT: u64 = 4_096;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Outcome {
    Return(Value),
    DivideByZero,
    IntegerOverflow,
    Unreachable,
}

const fn i32_result(value: i32) -> Outcome {
    Outcome::Return(Value::I32(value))
}

const fn i64_result(value: i64) -> Outcome {
    Outcome::Return(Value::I64(value))
}

fn number_cases() -> [(&'static str, &'static str, Outcome); 17] {
    [
        (
            "i32 wrap on add",
            "i32.const 2147483647 i32.const 1 i32.add",
            i32_result(i32::MIN),
        ),
        (
            "i64 wrap on add",
            "i64.const 9223372036854775807 i64.const 1 i64.add",
            i64_result(i64::MIN),
        ),
        (
            "i32 wrap on multiply",
            "i32.const -2147483648 i32.const 2 i32.mul",
            i32_result(0),
        ),
        (
            "i64 wrap on multiply",
            "i64.const -9223372036854775808 i64.const 2 i64.mul",
            i64_result(0),
        ),
        (
            "i32 signed quotient",
            "i32.const -17 i32.const 5 i32.div_s",
            i32_result(-3),
        ),
        (
            "i64 signed quotient",
            "i64.const -9876543210 i64.const 3 i64.div_s",
            i64_result(-3_292_181_070),
        ),
        (
            "i32 unsigned quotient",
            "i32.const -1 i32.const 2 i32.div_u",
            i32_result(i32::MAX),
        ),
        (
            "i64 unsigned quotient",
            "i64.const -1 i64.const 2 i64.div_u",
            i64_result(i64::MAX),
        ),
        (
            "i32 unsigned shift masks count",
            "i32.const -1 i32.const 33 i32.shr_u",
            i32_result(i32::MAX),
        ),
        (
            "i64 rotation masks count",
            "i64.const 1 i64.const 65 i64.rotl",
            i64_result(2),
        ),
        (
            "i32 signed comparison produces i32",
            "i32.const -1 i32.const 0 i32.lt_s",
            i32_result(1),
        ),
        (
            "i64 unsigned comparison produces i32",
            "i64.const -1 i64.const 0 i64.lt_u",
            i32_result(0),
        ),
        (
            "i64 zero extension",
            "i32.const -1 i64.extend_i32_u",
            i64_result(4_294_967_295),
        ),
        (
            "i64 sign extension",
            "i32.const -1 i64.extend_i32_s",
            i64_result(-1),
        ),
        (
            "i32 truncation",
            "i64.const 4294967297 i32.wrap_i64",
            i32_result(1),
        ),
        ("i64 popcnt", "i64.const -1 i64.popcnt", i64_result(64)),
        ("i64 eqz produces i32", "i64.const 0 i64.eqz", i32_result(1)),
    ]
}

fn trap_cases() -> [(&'static str, &'static str, &'static str, Outcome); 9] {
    [
        (
            "i32 divide by zero",
            "i32",
            "i32.const 9 i32.const 0 i32.div_s",
            Outcome::DivideByZero,
        ),
        (
            "i64 divide by zero",
            "i64",
            "i64.const 9 i64.const 0 i64.div_s",
            Outcome::DivideByZero,
        ),
        (
            "i32 unsigned divide by zero",
            "i32",
            "i32.const 9 i32.const 0 i32.div_u",
            Outcome::DivideByZero,
        ),
        (
            "i64 remainder by zero",
            "i64",
            "i64.const 9 i64.const 0 i64.rem_u",
            Outcome::DivideByZero,
        ),
        (
            "i32 signed quotient overflow",
            "i32",
            "i32.const -2147483648 i32.const -1 i32.div_s",
            Outcome::IntegerOverflow,
        ),
        (
            "i64 signed quotient overflow",
            "i64",
            "i64.const -9223372036854775808 i64.const -1 i64.div_s",
            Outcome::IntegerOverflow,
        ),
        (
            "i32 minimum remainder is zero",
            "i32",
            "i32.const -2147483648 i32.const -1 i32.rem_s",
            i32_result(0),
        ),
        (
            "i64 minimum remainder is zero",
            "i64",
            "i64.const -9223372036854775808 i64.const -1 i64.rem_s",
            i64_result(0),
        ),
        (
            "explicit unreachable",
            "i32",
            "unreachable",
            Outcome::Unreachable,
        ),
    ]
}

fn module(result: &str, body: &str) -> Vec<u8> {
    wat::parse_str(format!(
        "(module (func (export \"run\") (result {result}) {body}))"
    ))
    .expect("valid fixture WAT")
}

fn reference(bytes: &[u8], args: &[Value]) -> Outcome {
    let mut config = Config::default();
    config.consume_fuel(true);
    let engine = Engine::new(&config);
    let module = Module::new(&engine, bytes).expect("Wasmi reference validates fixture");
    let mut store = Store::new(&engine, ());
    store.set_fuel(100_000).expect("reference fuel is enabled");
    let instance = Linker::new(&engine)
        .instantiate_and_start(&mut store, &module)
        .expect("reference fixture has no imports or start");
    let run = instance
        .get_func(&store, "run")
        .expect("exported run function");
    let ty = run.ty(&store);
    assert_eq!(ty.results().len(), 1);
    let args: Vec<_> = args
        .iter()
        .map(|arg| match *arg {
            Value::I32(n) => Val::I32(n),
            Value::I64(n) => Val::I64(n),
        })
        .collect();
    let mut out = [Val::default_for_ty(ty.results()[0])];
    match run.call(&mut store, &args, &mut out) {
        Ok(()) => match out[0] {
            Val::I32(n) => i32_result(n),
            Val::I64(n) => i64_result(n),
            ref other => panic!("unexpected reference result: {other:?}"),
        },
        Err(error) => match error.as_trap_code() {
            Some(TrapCode::IntegerDivisionByZero) => Outcome::DivideByZero,
            Some(TrapCode::IntegerOverflow) => Outcome::IntegerOverflow,
            Some(TrapCode::UnreachableCodeReached) => Outcome::Unreachable,
            _ => panic!("unexpected reference failure: {error}"),
        },
    }
}

fn terminal(slice: Slice) -> (u64, Option<Outcome>) {
    match slice {
        Slice::Yielded { used } => (used, None),
        Slice::Returned { used, value } => (used, Some(Outcome::Return(value))),
        Slice::Trapped { used, reason } => {
            let outcome = match reason {
                Trap::DivideByZero => Outcome::DivideByZero,
                Trap::IntegerOverflow => Outcome::IntegerOverflow,
                Trap::Unreachable => Outcome::Unreachable,
                other => panic!("unexpected VM failure: {other:?}"),
            };
            (used, Some(outcome))
        }
    }
}

fn run_with_grants(program: &Program, args: &[Value], grant: u64) -> (u64, Outcome) {
    let mut vm = Vm::new(program, args).expect("valid VM arguments");
    let mut total = 0;
    for _ in 0..LIMIT {
        // A zero grant must not execute even the next instruction or charge fuel.
        assert_eq!(terminal(vm.advance(0)), (0, None));
        let (used, status) = terminal(vm.advance(grant));
        assert!(
            (1..=grant).contains(&used),
            "bad slice charge: {used}/{grant}"
        );
        total += used;
        assert!(
            total <= LIMIT,
            "small finite fixture exceeded the test budget"
        );
        if let Some(status) = status {
            assert_eq!(terminal(vm.advance(0)), (0, Some(status)));
            assert_eq!(terminal(vm.advance(7)), (0, Some(status)));
            return (total, status);
        }
        assert_eq!(used, grant, "yielded before spending the supplied grant");
    }
    panic!("small finite fixture did not finish within slice count");
}

fn parity(name: &str, bytes: &[u8], args: &[Value], expected: Outcome) {
    assert_eq!(reference(bytes, args), expected, "{name}: Wasmi result");
    let program = decode(bytes).unwrap_or_else(|error| panic!("{name}: decode: {error:?}"));
    let (fuel, full) = run_with_grants(&program, args, LIMIT);
    assert_eq!(full, expected, "{name}: whole slice");
    for grant in [1, 7] {
        assert_eq!(
            run_with_grants(&program, args, grant),
            (fuel, expected),
            "{name}: slice size {grant}",
        );
    }
}

#[test]
fn integer_results_match_wasmi_and_expected_values() {
    for (name, body, expected) in number_cases() {
        let result_type = match expected {
            Outcome::Return(Value::I32(_)) => "i32",
            Outcome::Return(Value::I64(_)) => "i64",
            _ => unreachable!("number fixture must return an integer"),
        };
        parity(name, &module(result_type, body), &[], expected);
    }
}

#[test]
fn integer_operator_families_match_fixed_signed_and_unsigned_examples() {
    // -2 exercises sign bits without making the unsigned and signed expectations equal.
    for (operator, expected32, expected64) in [
        ("add", 1, 1),
        ("sub", -5, -5),
        ("mul", -6, -6),
        ("div_s", 0, 0),
        ("div_u", 1_431_655_764, 6_148_914_691_236_517_204),
        ("rem_s", -2, -2),
        ("rem_u", 2, 2),
        ("and", 2, 2),
        ("or", -1, -1),
        ("xor", -3, -3),
        ("shl", -16, -16),
        ("shr_s", -1, -1),
        ("shr_u", 536_870_911, 2_305_843_009_213_693_951),
        ("rotl", -9, -9),
        ("rotr", -536_870_913, -2_305_843_009_213_693_953),
    ] {
        for (ty, expected) in [
            ("i32", i32_result(expected32)),
            ("i64", i64_result(expected64)),
        ] {
            let instruction = format!("{ty}.{operator}");
            let body = format!("{ty}.const -2 {ty}.const 3 {instruction}");
            parity(&instruction, &module(ty, &body), &[], expected);
        }
    }

    for (operator, expected) in [
        ("eq", 0),
        ("ne", 1),
        ("lt_s", 1),
        ("lt_u", 0),
        ("le_s", 1),
        ("le_u", 0),
        ("gt_s", 0),
        ("gt_u", 1),
        ("ge_s", 0),
        ("ge_u", 1),
    ] {
        for ty in ["i32", "i64"] {
            let instruction = format!("{ty}.{operator}");
            let body = format!("{ty}.const -2 {ty}.const 3 {instruction}");
            parity(
                &instruction,
                &module("i32", &body),
                &[],
                i32_result(expected),
            );
        }
    }

    for (ty, width, min) in [("i32", 32, i64::from(i32::MIN)), ("i64", 64, i64::MIN)] {
        for (operator, input, expected) in [
            ("clz", 1, width - 1),
            ("ctz", min, width - 1),
            ("popcnt", -2, width - 1),
        ] {
            let instruction = format!("{ty}.{operator}");
            let body = format!("{ty}.const {input} {instruction}");
            let expected = if ty == "i32" {
                i32_result(expected)
            } else {
                i64_result(i64::from(expected))
            };
            parity(&instruction, &module(ty, &body), &[], expected);
        }
        let instruction = format!("{ty}.eqz");
        let body = format!("{ty}.const 0 {instruction}");
        parity(&instruction, &module("i32", &body), &[], i32_result(1));
    }
}

#[test]
fn ordinary_arithmetic_traps_match_wasmi() {
    for (name, result_type, body, expected) in trap_cases() {
        parity(name, &module(result_type, body), &[], expected);
    }
}

const SUM: &str = r#"
(module (func (export "run") (param i32) (param i64) (result i64)
    local.get 0
    if
        loop
            local.get 1
            local.get 0
            i64.extend_i32_s
            i64.add
            local.set 1
            local.get 0
            i32.const 1
            i32.sub
            local.tee 0
            br_if 0
        end
    else
        i64.const 0
        local.set 1
    end
    local.get 1))
"#;

#[test]
fn structured_controls_and_explicit_return_match_wasmi() {
    // These empty blocks/loop/if have no parameters or results.
    parity(
        "empty and nested structured controls",
        &module(
            "i32",
            "i32.const 10 block loop end end i32.const 0 if end i32.const 11 i32.add",
        ),
        &[],
        i32_result(21),
    );
    parity(
        "taken branch to outer block keeps surrounding value, discards inner operands",
        &module(
            "i32",
            "i32.const 8 block block i32.const 99 br 1 end nop end i32.const 3 i32.add",
        ),
        &[],
        i32_result(11),
    );
    parity(
        "conditional branch forward not taken",
        &module(
            "i32",
            "(local i32) block i32.const 0 br_if 0 i32.const 3 local.set 0 end local.get 0",
        ),
        &[],
        i32_result(3),
    );
    parity(
        "conditional branch forward taken",
        &module(
            "i32",
            "(local i32) block i32.const -1 br_if 0 i32.const 3 local.set 0 end local.get 0",
        ),
        &[],
        i32_result(0),
    );
    parity(
        "explicit early return skips tail",
        &module("i64", "i64.const 41 return i64.const 99"),
        &[],
        i64_result(41),
    );
    let sum = wat::parse_str(SUM).expect("sum fixture parses");
    parity(
        "finite backwards branch",
        &sum,
        &[Value::I32(9), Value::I64(100)],
        i64_result(145),
    );
    parity(
        "else arm",
        &sum,
        &[Value::I32(0), Value::I64(100)],
        i64_result(0),
    );
}

#[test]
fn alternating_vms_keep_independent_parameters_and_execution_state() {
    let bytes = wat::parse_str(SUM).expect("sum fixture parses");
    let program = decode(&bytes).expect("decode sum fixture");
    let args = [
        [Value::I32(9), Value::I64(100)],
        [Value::I32(3), Value::I64(-100)],
    ];
    let expected = [i64_result(145), i64_result(-94)];
    let mut vms = args
        .each_ref()
        .map(|args| Vm::new(&program, args).expect("construct VM"));
    let mut results = [None, None];
    let mut used = [0, 0];
    for _ in 0..LIMIT {
        for i in 0..2 {
            if results[i].is_none() {
                let grant = [1, 7][i];
                assert_eq!(terminal(vms[i].advance(0)), (0, None));
                let (charged, status) = terminal(vms[i].advance(grant));
                assert!((1..=grant).contains(&charged));
                used[i] += charged;
                assert!(used[i] <= LIMIT, "alternating VM exceeded the test budget");
                results[i] = status;
            }
        }
        if results.iter().all(Option::is_some) {
            break;
        }
    }
    for i in 0..2 {
        assert_eq!(reference(&bytes, &args[i]), expected[i]);
        assert_eq!(results[i], Some(expected[i]));
        assert_eq!(
            (used[i], expected[i]),
            run_with_grants(&program, &args[i], LIMIT),
        );
        assert_eq!(terminal(vms[i].advance(7)), (0, Some(expected[i])));
    }
    assert_ne!(
        used[0], used[1],
        "fixtures must take different numbers of steps"
    );
}

#[test]
fn unsupported_valid_modules_are_rejected_without_instantiation() {
    let examples = [
        (
            "symbolic import",
            "(module (import \"example\" \"clock\" (func)) (func (export \"run\") (result i32) i32.const 1))",
        ),
        (
            "memory declaration",
            "(module (memory 1) (func (export \"run\") (result i32) i32.const 1))",
        ),
        (
            "table declaration",
            "(module (table 1 funcref) (func (export \"run\") (result i32) i32.const 1))",
        ),
        (
            "global declaration",
            "(module (global i32 (i32.const 1)) (func (export \"run\") (result i32) i32.const 1))",
        ),
        (
            "floating point instruction",
            "(module (func (export \"run\") (result i32) f32.const 1 drop i32.const 1))",
        ),
        (
            "function call",
            "(module (func (result i32) i32.const 1) (func (export \"run\") (result i32) call 0))",
        ),
        (
            "start section",
            "(module (func) (start 0) (func (export \"run\") (result i32) i32.const 1))",
        ),
        (
            "implicit function label",
            "(module (func (export \"run\") (result i32) i32.const 1 br 0))",
        ),
        (
            "indexed value-producing loop",
            "(module (type (func (result i32))) (func (export \"run\") (result i32) loop (type 0) i32.const 1 end))",
        ),
        (
            "multiple results",
            "(module (func (export \"run\") (result i32 i32) i32.const 1 i32.const 2))",
        ),
        (
            "custom name section from ordinary named function",
            "(module (func $named (export \"run\") (result i32) i32.const 1))",
        ),
        (
            "wrong export name",
            "(module (func (export \"main\") (result i32) i32.const 1))",
        ),
    ];
    let engine = Engine::default();
    for (name, text) in examples {
        let bytes = wat::parse_str(text).unwrap_or_else(|error| panic!("{name}: WAT: {error}"));
        assert!(
            Module::new(&engine, &bytes[..]).is_ok(),
            "{name}: should be valid core Wasm"
        );
        assert!(
            matches!(decode(&bytes), Err(DecodeError::Unsupported)),
            "{name}: expected the unsupported diagnostic"
        );
    }
}

#[test]
fn mistyped_numeric_result_is_rejected_by_both_validators() {
    // Valid binary framing, but not a valid module: the body returns the wrong type.
    let bytes = module("i32", "i64.const 1");
    assert!(Module::new(&Engine::default(), &bytes[..]).is_err());
    assert!(matches!(decode(&bytes), Err(DecodeError::Invalid)));
}

#[test]
fn valid_extra_locals_are_refused_by_the_explicit_subset_limit() {
    // An otherwise routine function with one too many declared local slots.
    let declarations = format!("(local {}) i32.const 1", vec!["i32"; 17].join(" "));
    let bytes = module("i32", &declarations);
    assert!(Module::new(&Engine::default(), &bytes[..]).is_ok());
    assert!(matches!(decode(&bytes), Err(DecodeError::Limit)));
}

#[test]
fn exact_grant_boundary_yields_before_charging_the_final_halt() {
    let bytes = module("i32", "i32.const 4 i32.const 7 i32.add");
    let program = decode(&bytes).expect("decode addition fixture");
    let mut vm = Vm::new(&program, &[]).expect("prepare addition fixture");
    // Constants, add, then Halt: the first three instructions do not return.
    assert_eq!(terminal(vm.advance(3)), (3, None));
    assert_eq!(terminal(vm.advance(0)), (0, None));
    assert_eq!(terminal(vm.advance(1)), (1, Some(i32_result(11))));
    assert_eq!(terminal(vm.advance(100)), (0, Some(i32_result(11))));
}

#[test]
fn untyped_i32_select_calibrates_and_clamps_with_exact_fuel() {
    let bytes = wat::parse_str(include_str!("../miniwasm-fixtures/select-calibrate.wat"))
        .expect("assemble reviewed calibration fixture");
    let program = decode(&bytes).expect("decode calibration fixture");
    let cases = [
        ([240, 15, 100, 1], 255),
        ([240, 15, 900, 0], 850),
        ([-390, -20, 100, -1], -400),
    ];
    for (args, value) in cases {
        let args = args.map(Value::I32);
        let expected = i32_result(value);
        assert_eq!(reference(&bytes, &args), expected);
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &args, grant), (21, expected));
        }
    }
}

#[test]
fn untyped_i64_select_keeps_outer_value_and_charges_one_step() {
    // The surrounding value predates both live block floors. Selecting and
    // storing a local leaves that surrounding value untouched.
    let fixture = r#"(module (func (export "run") (param i32) (result i64) (local i64)
        i64.const 23
        block
            block
                i64.const -9223372036854775808
                i64.const 9223372036854775807
                local.get 0
                select
                local.set 1
            end
        end
        local.get 1
        i64.xor))"#;
    let bytes = wat::parse_str(fixture).unwrap();
    let program = decode(&bytes).unwrap();
    for (condition, bits) in [(0, i64::MAX), (1, i64::MIN), (-1, i64::MIN)] {
        let args = [Value::I32(condition)];
        let expected = i64_result(bits ^ 23);
        assert_eq!(reference(&bytes, &args), expected);
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &args, grant), (13, expected));
        }
        let mut vm = Vm::new(&program, &args).unwrap();
        assert_eq!(terminal(vm.advance(6)), (6, None)); // Stops before select.
        assert_eq!(terminal(vm.advance(0)), (0, None));
        assert_eq!(terminal(vm.advance(1)), (1, None)); // Select alone.
        assert_eq!(terminal(vm.advance(5)), (5, None)); // Stops before Halt.
        assert_eq!(terminal(vm.advance(1)), (1, Some(expected)));
        assert_eq!(terminal(vm.advance(13)), (0, Some(expected)));
    }
}

#[test]
fn select_does_not_skip_eager_operands_or_expand_the_typed_profile() {
    // The second candidate's ordinary divide-by-zero is evaluated even when
    // the later condition would have selected the first one.
    let eager = module(
        "i32",
        "i32.const 7 i32.const 9 i32.const 0 i32.div_s i32.const 1 select",
    );
    let program = decode(&eager).unwrap();
    assert_eq!(reference(&eager, &[]), Outcome::DivideByZero);
    for grant in [1, 7, LIMIT] {
        assert_eq!(
            run_with_grants(&program, &[], grant),
            (4, Outcome::DivideByZero)
        );
    }
    let typed = module(
        "i32",
        "i32.const 7 i32.const 9 i32.const 1 select (result i32)",
    );
    assert_eq!(reference(&typed, &[]), i32_result(7));
    assert!(matches!(decode(&typed), Err(DecodeError::Unsupported)));
    let floating = module(
        "i32",
        "f32.const 1 f32.const 2 i32.const 0 select drop i32.const 3",
    );
    assert_eq!(reference(&floating, &[]), i32_result(3));
    assert!(matches!(decode(&floating), Err(DecodeError::Unsupported)));
}

#[test]
fn scalar_if_guarded_i64_rate_matches_wasmi_at_all_slice_sizes() {
    let bytes = wat::parse_str(include_str!("../miniwasm-fixtures/guarded-rate.wat"))
        .expect("assemble reviewed rate fixture");
    let program = decode(&bytes).unwrap();
    for (args, want, fuel) in [
        ([7, 3, 400, -11], 2_322, 14),
        ([7, 0, 400, -11], 389, 7),
        ([-7, 3, 400, -11], -2_344, 14),
        ([i32::MIN, -1, 0, 0], 2_147_483_648_000, 14),
    ] {
        let args = [
            Value::I32(args[0]),
            Value::I32(args[1]),
            Value::I64(i64::from(args[2])),
            Value::I64(i64::from(args[3])),
        ];
        let expected = i64_result(want);
        assert_eq!(reference(&bytes, &args), expected);
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &args, grant), (fuel, expected));
        }
    }
}

#[test]
fn scalar_if_evaluates_only_the_selected_i32_arm_and_charges_exact_slices() {
    let bytes = wat::parse_str(
        r#"(module (func (export "run") (param i32) (result i32)
        local.get 0
        if (result i32)
            i32.const 120
            local.get 0
            i32.div_s
        else
            i32.const -999
        end))"#,
    )
    .unwrap();
    let program = decode(&bytes).unwrap();
    for (denominator, want, fuel) in [(1, 120, 8), (-1, -120, 8), (0, -999, 5)] {
        let args = [Value::I32(denominator)];
        let expected = i32_result(want);
        assert_eq!(reference(&bytes, &args), expected);
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &args, grant), (fuel, expected));
        }
        let mut vm = Vm::new(&program, &args).unwrap();
        assert_eq!(terminal(vm.advance(fuel - 1)), (fuel - 1, None));
        assert_eq!(terminal(vm.advance(0)), (0, None));
        assert_eq!(terminal(vm.advance(1)), (1, Some(expected)));
        assert_eq!(terminal(vm.advance(1)), (0, Some(expected)));
    }
}

#[test]
fn scalar_if_maintains_the_outer_operand_floor_when_empty_labels_branch() {
    let bytes = wat::parse_str(
        r#"(module (func (export "run") (param i32) (result i64) (local i64)
        i64.const 23
        block
            local.get 0
            if (result i64)
                br 1
            else
                block
                    br 0
                    nop
                end
                i64.const 4
            end
            local.set 1
        end
        local.get 1
        i64.add))"#,
    )
    .unwrap();
    let program = decode(&bytes).unwrap();
    for (taken, want, fuel) in [(1, 23, 8), (0, 27, 13)] {
        let args = [Value::I32(taken)];
        let expected = i64_result(want);
        assert_eq!(reference(&bytes, &args), expected);
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &args, grant), (fuel, expected));
        }
    }
}

#[test]
fn scalar_if_keeps_the_validator_and_rejects_other_result_control_profiles() {
    for body in [
        "i32.const 1 if (result i32) i32.const 7 br 0 else i32.const 9 end",
        "i32.const 1 if (result i32) i32.const 7 i32.const 1 br_if 0 else i32.const 9 end",
        "loop (result i32 i64) i32.const 7 i64.const 9 end drop",
    ] {
        let bytes = module("i32", body);
        assert_eq!(reference(&bytes, &[]), i32_result(7), "{body}");
        assert!(
            matches!(decode(&bytes), Err(DecodeError::Unsupported)),
            "{body}"
        );
    }
    let indexed = wat::parse_str(
        r#"(module (type (func (result i32)))
        (func (export "run") (type 0)
            i32.const 1 if (type 0) i32.const 7 else i32.const 9 end))"#,
    )
    .unwrap();
    assert_eq!(reference(&indexed, &[]), i32_result(7));
    assert!(matches!(decode(&indexed), Err(DecodeError::Unsupported)));
    for body in [
        "i32.const 1 if (result i32) i32.const 7 else i64.const 9 end",
        "i32.const 1 if (result i32) i32.const 7 end",
    ] {
        let bytes = module("i32", body);
        assert!(
            Module::new(&Engine::default(), &bytes[..]).is_err(),
            "{body}"
        );
        assert!(
            matches!(decode(&bytes), Err(DecodeError::Invalid)),
            "{body}"
        );
    }
}

#[test]
fn scalar_block_keeps_i32_payload_when_branch_is_not_taken() {
    let bytes = wat::parse_str(
        r#"(module (func (export "run") (param i32) (result i32)
        i32.const 100
        block (result i32)
            i32.const 15
            local.get 0
            br_if 0
            i32.const 2
            i32.add
        end
        i32.add))"#,
    )
    .unwrap();
    let program = decode(&bytes).unwrap();
    for (condition, want, fuel) in [(1, 115, 7), (-1, 115, 7), (0, 117, 10)] {
        let args = [Value::I32(condition)];
        let expected = i32_result(want);
        assert_eq!(reference(&bytes, &args), expected);
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &args, grant), (fuel, expected));
        }
    }
}

#[test]
fn scalar_block_direct_branch_discards_only_inner_temporaries() {
    let bytes = module(
        "i64",
        "i64.const 4294967299
        block (result i64)
            block
                i64.const 2026
                i64.const -23
                br 1
            end
            i64.const 99
        end
        i64.add",
    );
    let program = decode(&bytes).unwrap();
    let expected = i64_result(4_294_967_276);
    assert_eq!(reference(&bytes, &[]), expected);
    for grant in [1, 7, LIMIT] {
        assert_eq!(run_with_grants(&program, &[], grant), (8, expected));
    }
}

#[test]
fn scalar_block_keeps_validation_and_rejects_indexed_and_multiple_results() {
    let wrong = module("i32", "block (result i32) i64.const 7 end");
    assert!(Module::new(&Engine::default(), &wrong[..]).is_err());
    assert!(matches!(decode(&wrong), Err(DecodeError::Invalid)));

    let indexed = wat::parse_str(
        r#"(module (type (func (result i32)))
        (func (export "run") (type 0) block (type 0) i32.const 7 end))"#,
    )
    .unwrap();
    assert_eq!(reference(&indexed, &[]), i32_result(7));
    assert!(matches!(decode(&indexed), Err(DecodeError::Unsupported)));

    let multiple = module(
        "i32",
        "block (result i32 i64) i32.const 7 i64.const 11 end drop",
    );
    assert_eq!(reference(&multiple, &[]), i32_result(7));
    assert!(matches!(decode(&multiple), Err(DecodeError::Unsupported)));
}

#[test]
fn calibrated_reading_matches_wasmi_with_exact_branch_charges() {
    let bytes =
        wat::parse_str(include_str!("../miniwasm-fixtures/calibrated-reading.wat")).unwrap();
    let program = decode(&bytes).unwrap();
    for (raw, cached, offset, healthy, want, fuel) in [
        (240, 510, -11, 0, 499, 9),
        (240, 510, -11, 1, 709, 15),
        (-20, 510, 7, -1, -53, 15),
    ] {
        let args = [
            Value::I64(raw),
            Value::I64(cached),
            Value::I64(offset),
            Value::I32(healthy),
        ];
        let expected = i64_result(want);
        assert_eq!(reference(&bytes, &args), expected);
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &args, grant), (fuel, expected));
        }
        let mut vm = Vm::new(&program, &args).unwrap();
        assert_eq!(terminal(vm.advance(6)), (6, None));
        assert_eq!(terminal(vm.advance(0)), (0, None));
        assert_eq!(terminal(vm.advance(1)), (1, None));
        assert_eq!(terminal(vm.advance(fuel - 8)), (fuel - 8, None));
        assert_eq!(terminal(vm.advance(1)), (1, Some(expected)));
        assert_eq!(terminal(vm.advance(1)), (0, Some(expected)));
    }
}

#[test]
fn br_table_bounded_default_and_four_entries_preserve_prefix() {
    for labels in ["0", "0 0 0 0 0"] {
        let bytes = module(
            "i32",
            &format!(
                "i32.const 40 block i32.const 99 i32.const 0 br_table {labels} end i32.const 2 i32.add"
            ),
        );
        let expected = i32_result(42);
        assert_eq!(reference(&bytes, &[]), expected);
        let program = decode(&bytes).unwrap();
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &[], grant), (8, expected));
        }
    }
}

#[test]
fn br_table_rejects_valid_out_of_profile_counts_and_destinations() {
    for body in [
        "block i32.const 0 br_table 0 0 0 0 0 0 end i32.const 42",
        "loop i32.const 0 br_table 0 end i32.const 42",
        "i32.const 1 if i32.const 0 br_table 0 end i32.const 42",
        "block (result i32) i32.const 42 i32.const 0 br_table 0 end",
        "i32.const 42 i32.const 0 br_table 0",
    ] {
        let bytes = module("i32", body);
        assert!(
            Module::new(&Engine::default(), &bytes[..]).is_ok(),
            "{body}"
        );
        assert!(
            matches!(decode(&bytes), Err(DecodeError::Unsupported)),
            "{body}"
        );
    }
}

#[test]
fn duration_table_matches_wasmi_with_exact_reached_fuel() {
    let bytes = wat::parse_str(include_str!("../miniwasm-fixtures/duration-seconds.wat")).unwrap();
    let program = decode(&bytes).unwrap();
    for (duration, unit, fuel, expected) in [
        (2, 0, 10, i64_result(120)),
        (-2, 1, 10, i64_result(-7200)),
        (2, 2, 10, i64_result(172800)),
        (i64::MAX, 1, 10, i64_result(-3600)),
        (2, 3, 7, Outcome::Unreachable),
        (2, -1, 7, Outcome::Unreachable),
        (2, i32::MIN, 7, Outcome::Unreachable),
    ] {
        let args = [Value::I64(duration), Value::I32(unit)];
        assert_eq!(reference(&bytes, &args), expected);
        for grant in [1, 7, LIMIT] {
            assert_eq!(run_with_grants(&program, &args, grant), (fuel, expected));
        }
        let mut vm = Vm::new(&program, &args).unwrap();
        assert_eq!(terminal(vm.advance(fuel - 1)), (fuel - 1, None));
        assert_eq!(terminal(vm.advance(0)), (0, None));
        assert_eq!(terminal(vm.advance(1)), (1, Some(expected)));
        assert_eq!(terminal(vm.advance(7)), (0, Some(expected)));
    }
}

#[test]
fn scalar_loop_results_match_wasmi_with_precise_backedge_fences() {
    let simple = module("i32", "loop (result i32) i32.const -23 end");
    check_scalar_loop(&simple, &[], 4, i32_result(-23));

    let bytes = wat::parse_str(
        r#"(module (func (export "run") (param i32) (result i64)
        i64.const 4294967299
        loop (result i64)
            block
                i64.const 23
                local.get 0
                i32.const 1
                i32.sub
                local.tee 0
                br_if 1
                i64.const 0
                i64.add
                drop
            end
            i64.const -23
        end
        i64.add))"#,
    )
    .unwrap();
    for count in [1, 3] {
        let fuel = 10 + 7 * count;
        check_scalar_loop(
            &bytes,
            &[Value::I32(count as i32)],
            fuel,
            i64_result(4_294_967_276),
        );
    }
}

fn check_scalar_loop(bytes: &[u8], args: &[Value], fuel: u64, result: Outcome) {
    assert_eq!(reference(bytes, args), result);
    let program = decode(bytes).unwrap();
    for grant in [1, 7, LIMIT] {
        assert_eq!(run_with_grants(&program, args, grant), (fuel, result));
    }
    for prefix in 0..fuel {
        let mut vm = Vm::new(&program, args).unwrap();
        assert_eq!(terminal(vm.advance(prefix)), (prefix, None));
        for step in prefix..fuel {
            assert_eq!(terminal(vm.advance(0)), (0, None));
            assert_eq!(
                terminal(vm.advance(1)),
                (1, (step + 1 == fuel).then_some(result))
            );
        }
        assert_eq!(terminal(vm.advance(0)), (0, Some(result)));
        assert_eq!(terminal(vm.advance(7)), (0, Some(result)));
    }
}

#[test]
fn scalar_loop_keeps_validator_and_other_profiles_closed() {
    let invalid = module("i32", "loop (result i32) i64.const 42 end");
    assert!(Module::new(&Engine::default(), &invalid[..]).is_err());
    assert!(matches!(decode(&invalid), Err(DecodeError::Invalid)));
    for body in [
        "loop (result f32) f32.const 1 end drop i32.const 42",
        "loop (result i32) i32.const 0 br_table 0 end",
        "loop (result i32) unreachable f32.const 1 drop i32.const 42 end",
        "i32.const 42 loop (param i32) (result i32) end",
    ] {
        let valid = module("i32", body);
        assert!(
            Module::new(&Engine::default(), &valid[..]).is_ok(),
            "{body}"
        );
        assert!(
            matches!(decode(&valid), Err(DecodeError::Unsupported)),
            "{body}"
        );
    }
}

#[test]
fn heating_degree_days_keep_exact_long_and_short_grants() {
    let bytes =
        wat::parse_str(include_str!("../miniwasm-fixtures/heating-degree-days.wat")).unwrap();
    let program = decode(&bytes).unwrap();
    let cases = [
        ([-30, 180, 100, 365], 14629, i32_result(17370)),
        ([-30, 180, 100, 3660], 146429, i32_result(174964)),
        ([20, 0, 150, 365], 14629, i32_result(47450)),
        ([150, 200, 100, 365], 14629, i32_result(0)),
        ([-30, 180, 100, 0], 26, i32_result(0)),
        ([-300, 50, 50, 7], 309, i32_result(2447)),
        ([-30, 180, 100, 3661], 21, Outcome::Unreachable),
        ([-30, -1, 100, 365], 21, Outcome::Unreachable),
    ];
    const LONG_CAP: u64 = 200_000;
    for (raw, cost, expected) in cases {
        let args = raw.map(Value::I32);
        assert_eq!(reference_heating(&bytes, &args), expected);
        for grant in [7, 127, LONG_CAP] {
            let mut vm = Vm::new(&program, &args).unwrap();
            let mut used_total = 0;
            loop {
                let (used, status) = terminal(vm.advance(grant));
                assert!((1..=grant).contains(&used));
                used_total += used;
                assert!(used_total <= LONG_CAP);
                if let Some(result) = status {
                    assert_eq!((used_total, result), (cost, expected));
                    assert_eq!(terminal(vm.advance(0)), (0, Some(expected)));
                    break;
                }
                assert_eq!(used, grant);
            }
        }
        if cost < 1000 {
            assert_eq!(run_with_grants(&program, &args, 1), (cost, expected));
        }
    }
}

fn reference_heating(bytes: &[u8], args: &[Value; 4]) -> Outcome {
    let mut config = Config::default();
    config.consume_fuel(true);
    let engine = Engine::new(&config);
    let module = Module::new(&engine, bytes).unwrap();
    let mut store = Store::new(&engine, ());
    store.set_fuel(1_000_000).unwrap();
    let instance = Linker::new(&engine)
        .instantiate_and_start(&mut store, &module)
        .unwrap();
    let run = instance
        .get_typed_func::<(i32, i32, i32, i32), i32>(&store, "run")
        .unwrap();
    let [Value::I32(a), Value::I32(b), Value::I32(c), Value::I32(d)] = *args else {
        unreachable!()
    };
    match run.call(&mut store, (a, b, c, d)) {
        Ok(n) => i32_result(n),
        Err(e) => {
            assert_eq!(e.as_trap_code(), Some(TrapCode::UnreachableCodeReached));
            Outcome::Unreachable
        }
    }
}
