# MiniWasm scalar result block: conformance gate

Parent: b8543297155ac74914eba894274556fe08bfa692
(tree c34fe209793b5380fc60c0f7ba236b4223d0f5f9). Research example only.

## Scope and independent review

Admit one inline i32 or i64 result on `block`, with zero inputs. On
normal End, require exactly one live value of the recorded type above the
block floor. A reached branch to a result block checks the payload above
the current (innermost) floor before unwinding, discards intermediate
values/labels but not anything below the target floor, transfers exactly
one value without charging a second operation, and skips target End.
Taken `br_if` follows the same rule after consuming its condition; an
untaken condition leaves the branch value in place. All normal existing
empty label semantics and other operations remain unchanged. Keep
branches targeting result-typed if, result loops, type-index signatures,
multivalue and any capability-declaring modules outside this subset.
Keep the existing full Wasmparser validation before a runnable Program,
all fixed limits and the reserve-before-state-update fuel path. Review
those invariants independently before adoption.

## Exact passing conditions

- One small checked-in source fixture, calibrated sensor reading with
  cached fallback. Four arguments (i64 raw, i64 cached, i64 offset,
  i32 healthy); push offset below the destination frame. A nested empty
  block checks health and exits outward early with cached reading on
  zero, or falls through and computes raw times a fixed gain of 3 on
  nonzero. Final addition wraps at i64 width. No imports or memory.
- Independently known (raw,cached,offset,healthy) results and reached
  units (including Halt): (240,510,-11,0) => 499 / 9,
  (240,510,-11,1) => 709 / 15, (-20,510,7,-1) => -53 / 15.
  Test partition 1/7/full, zero grant, sticky terminal; grant 6 before
  branch, then 1 charges only the branch. Exact grant completes; one
  below 9/15 exhausts in the runner. Compare the same bytes/results
  against stock pinned Wasmi without equating fuel units.
- Separate ordinary conformance for i32 results and untaken `br_if`
  retaining its payload, and direct `br` to an i64 result block past
  an inner label with a live temporary to discard. Preserve a sentinel
  below the destination. Prove ordinary wrong-result types fail normal
  Wasm validation and otherwise valid outside-scope structured forms
  stay rejected. No tests exercising vulnerabilities.
- Focused existing MiniWasm example suite plus actual assembler,
  MiniWasm and Wasmi example entry points on native Linux with the
  locked build. No timing requirement or throughput claim. No product,
  dependency, host-permission, toolchain-floor or CI matrix change.

No adoption if an expected result, exact reached fuel, validation
rejection, invariant review or existing focused test fails.
