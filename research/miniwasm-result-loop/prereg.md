# MiniWasm inline result loop: one compatibility gate, no timing

Public exact parent dc9d6051b0cfe8b71e6198f4fd0ead4e56f29b0f,
tree d81976b06c7e125e644f9bd908ef33d0060e23db. Freeze before
source edits/builds. Research example only. Current validator and
feature flags are not altered. No new dependencies, unsafe, JIT,
host/network/memory capabilities, product/default or runner changes.

## One allowed gap

Only plain core zero-parameter loop with one inline i32/i64 result,
alongside already-supported empty loops. Decode through existing
scalar-result filter, keeping indexed signatures, loop params,
multivalue, implicit function branches and existing br_table loop
targets unsupported. Full validator precedes any execution; all
module size/operation/locals/stack/control bounds unchanged, including
unreachable-code whitelist. Loop branch targets have zero result
transfer, regardless of loop declaration. A taken br/br_if truncates
to that loop's existing floor, unwinds inner labels, retains the
loop frame and jumps to its body. Untaken br_if pops only the i32
condition. Only normal matching End checks exact floor+1 and type;
outer live values are preserved. All decoded operations charge
exactly one MiniWasm unit before execution, sticky terminal unchanged.

## Practical finite fixture

One exact owned single (i32,i32,i32,i32)->i32 module, fixed no memory,
imports, tables, names/custom or second functions. Synthetic daily
heating degree-days in tenths of degree × days; no real forecasting
claim. Input base and threshold in [-1000,1000], amplitude [0,1000],
days [0,3660], otherwise ordinary unreachable. Zero days exits with
zero. In the result-i32 loop do one meaningful contribution per day:
phase=i mod 365, triangle=min(phase,364-phase), temperature=base+
floor(amplitude*triangle/182), add max(0,threshold-temperature).
Nonnegative product; all quantities bounded (sum <=7,320,000).
No data padding, all actual days used; final accumulator only pushed
as result on fallthrough. Keep exact WAT/hash and an independent
host-language oracle and static reached-op derivation before execution.
Use exact outputs:
- (-30,180,100,365) = 17,370; (-30,180,100,3660) = 174,964
- (20,0,150,365) = 47,450; (150,200,100,365) = 0
- (-30,180,100,0) = 0; (-300,50,50,7) = 2,447
- 3661 days and negative amplitude trap unreachable
Use one site-independent integer workload for future bounded interpreter
comparison, not a timing series now. The same math can already be
rewritten using an empty loop and explicit accumulator local get; the
gain is accepting its actual core result-loop bytecode.

## Independent exact QA, not a benchmark

Freeze exact workload and per-case MiniWasm static step formula before
CLI execution. Actual unchanged stock MiniWasm on the same module
must return miniwasm_unsupported at prepare. Candidate plus unchanged
Wasmi reference validate the same immutable bytes, giving expected
outputs/traps using one explicit per-engine allowance at most 1,000,000
and fresh instance per CLI call. Record exact reached fuel in each
engine's units independently, one-unit-short exhaustion on the main
annual case (Wasmi may leave unused fuel in the failed block), no
equating units, no elapsed/throughput claims or times in result proof.
Prefer local GNU x86-64 pinned Rust1.100.1 locked/offline builds;
nonroot with external 128 MiB per-child address space, empty PATH, no
side effects outside owned staging. No release, default, or CI edits.

Focused independent conformance: both i32/i64 End and normal nested
backedge with a live but discarded temporary above the loop floor,
untaken branch retaining ordinary operands, preserved prefix below
loop, one-step grant fences across backedge/final End, zero/no advance
and sticky terminal; differential expectations against unchanged
Wasmi. For bounded long arms use MiniWasm repeated 7/127 grants and
long single grant, 1 for short fixtures, exact totals and checked max.
If measuring Wasmi resumability, use only independent test code and its
existing resumable fuel API with sufficient required fuel grants; the
stock reference CLI is single-grant, do not describe it as resumable.
At minimum report named per-engine exhaustion and exact units.
Targeted normal out-of-scope cases: indexed loop, loops with params
or multivalue, result f32, br_table-to-loop, wrong End result/tag,
unreachable excluded operator. Existing scoped negative tests for
valid result loops updated to test the new acceptance and deliberately
unsupported neighbors, not broadly deleted. Unchanged observer/size
caps; no runnable benchmark or size claim from coverage. Stop if any
other production change or semantics/cap extension would be needed.
