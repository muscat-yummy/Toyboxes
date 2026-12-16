# MiniWasm bounded forward branch table

Exact public parent e8e6b8cfe71cd39202c0648cd4030f9949a950db
(tree 3d3d72eca073162d51487bd67a05bb3f7e996b12).

## Decision and scope

Test one closed scalar capability, not performance. Existing short
fixture timings cannot separate executable launch from a useful
scheduler or engine decision, and the previous warmed rolling-loop
rewrite was rejected on independent data. Do not repeat it.

Permit core `br_table` with up to four explicit choices and one
default, all targeting explicit, empty-result blocks. Check every
target, including unused choices and the default, before producing a
runnable program. Keep result-bearing blocks, loops, if labels and the
implicit function label outside this new operation. Ordinary existing
branches remain unchanged. Use inline fixed-size storage only; do not
widen the operation on the tested x86-64 Rust layout, allocate per
table, expand existing limits, or add a capability. Leave full
Wasmparser validation enabled. One charged operation consumes one
i32 selector, selects by unsigned index (negative selects default),
and transfers as the existing empty-block branch does, preserving the
prefix below the target floor and skipping the target End.

## Exact acceptance

- One file, an import-free duration unit converter with i64 value and
  i32 unit selector. An indexed mode selects minutes, hours or days as
  wrapping i64 seconds; unsupported units trap. Use four fixed nested
  empty blocks, three explicit choices and one default. Compare
  exactly the same assembled bytes and outcomes with pinned Wasmi.
- Cases `(2,0) => 120`, `(-2,1) => -7200`, `(2,2) => 172800` and
  `(i64::MAX,1) => -3600` each return in 10 reached MiniWasm
  operations. Units `3`, `-1` and `i32::MIN` take the default and
  trap at operation 7. Check the last available unit in each path, zero
  grant and sticky terminal state. Wasmi fuel numbers are different
  units and are not used for equivalence.
- Independently verify bounded zero-entry/default-only and four-entry
  cases, reject a valid five-entry table and valid out-of-scope targets
  (a loop, if, result block or implicit function); ensure ordinary
  direct branches still work. Verify selector/prefix/one-unit behavior
  across allocations of 1, 7 or a full allowance, and retain all
  existing focused tests. Use benign owned modules only.
- Native actual assembler and both runner commands after independent
  focused QA, locked offline on existing trusted Rust, no extra
  platform matrix, latency claim, product or release changes.

No adoption if any scoped invariant, measured native layout, existing
test, typed oracle or exact reached-unit check fails.
