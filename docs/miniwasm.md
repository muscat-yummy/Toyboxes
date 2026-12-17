# MiniWasm: independent integer interpreter experiment

MiniWasm is a maintainer experiment in `examples/`, not the ToyBoxes
runtime, CLI command, SDK backend or an automatic fallback. It implements
a narrow set of [core WebAssembly integer and control operations](https://webassembly.github.io/spec/core/bikeshed/)
in safe Rust without Wasmi in its execution path. The already locked
`wasmparser` supplies binary parsing and type validation; this is an
independent executor, not a new Wasm parser or a comprehensive security
boundary. A separate reference executable uses pinned Wasmi 2.0.6.

## Execution contract

- A core Wasm input of at most 16 KiB may define a single scalar function,
  export it as `run`, take up to four i32/i64 arguments and return one
  i32/i64. The prototype admits at most 16 parameter/local slots in
  total, 1,024 decoded operations, 128 operand slots and 16 explicitly
  nested control labels.
- The prototype accepts integer constants, locals, listed scalar
  arithmetic, bitwise and comparison operations, integer width
  conversions, untyped integer `select`, and structured control flow.
  A `block`, `if`, or `loop` can have an empty signature or one inline
  `i32` or `i64` result; a result-typed `if` requires an explicit `else`.
  A result loop checks its value on normal fallthrough. A branch back
  to a loop has no payload: loop parameters and indexed control
  signatures are not supported. A branch to a result-typed block
  carries its value out to the block's continuation; an untaken
  `br_if` leaves that value on the stack. Branches to result-typed
  `if` labels remain unsupported. A `return` may end the outer
  function. Annotated `select`, branches to the implicit
  function label and calls are not supported. See
  `examples/miniwasm/ir.rs` for the exact instruction list.
- No memory, imports, tables, mutable module globals, data segments,
  start function, host communication, JIT or native guest instructions.
  Unknown sections and unsupported operations are rejected, including
  operations in unreachable code. There is no automatic capability or
  compatibility fallback.
- Each VM starts with its own fixed-size operands, locals and control
  labels. The program is immutable and separate from continued execution
  state. The runner explicitly supplies a finite allowance. A running
  VM charges one unit before each executed decoded operation, then
  yields before fetching another when the supplied allowance is empty.
  The caller can resume exactly that VM. A return or trap is sticky;
  a terminal recheck consumes no additional units.
- An instruction unit is this interpreter's own abstract cost and has
  no numeric equivalence to Wasmi fuel or to CPU time. The fixed sizes
  limit program and execution state, not all parser/allocator/process
  overhead. Kernel peak RSS and address-space caps in benchmark runs
  are external observations or controls, not engine promises.

No SDK, language pack, host function, virtual filesystem, networking,
scheduling/pool or deployment semantics are inherited by this
experiment. It cannot run even the small PocketPy distribution. Do not
make it a generic executor for arbitrary untrusted workloads from this
evidence.

## Example: select a sensor reading

The [calibration fixture](../examples/miniwasm-fixtures/select-calibrate.wat)
adds a signed offset with i32 wrapping, uses the fallback when the sensor
is not healthy, then clamps the signed result to −400…850 tenths of a
degree Celsius. `select` uses two already evaluated values of the same
integer width. An i32 condition of zero chooses the second value; any
other i32 value chooses the first.

From the repository root, use a new output path for the assembler:

```sh
cargo +1.100.1 run --locked --example assemble -- examples/miniwasm-fixtures/select-calibrate.wat select-calibrate.wasm
cargo +1.100.1 run --locked --example miniwasm -- select-calibrate.wasm --fuel 21 --runs 1 -- 240 15 100 1
```

| Arguments: raw, offset, fallback, healthy | i32 result |
| --- | ---: |
| `240 15 100 1` | 255 |
| `240 15 900 0` | 850 |
| `-390 -20 100 -1` | −400 |

Each case takes 21 MiniWasm instruction units, including the final Halt.
On Linux x86-64 with Rust 1.100.1, the actual runner and the Wasmi
reference returned all three values above for the same 78-byte module
(SHA-256 `4d63fd08f3f220bf091648b9b483baa9b088a60401b77f8cea6793c43e7696d2`).
With a 20-unit MiniWasm allowance, the first case reported fuel
exhaustion instead of a return. Exact sliced tests also cover i64
values inside nested labels and normal eager operand evaluation.
Reference fuel uses a different unit; this is conformance only.

## Example: guard a fixed-point rate

The [guarded-rate fixture](../examples/miniwasm-fixtures/guarded-rate.wat)
uses `if (result i64)` to compute a rate in thousandths when the count is
nonzero, or use a cached rate when the count is zero. Unlike `select`,
`if` executes only the chosen arm. The zero-count arm does not execute
the division. Both arms leave one i64 result when they fall through.
An offset pushed before the `if` remains below its result and is added
afterward.

The sum and count are i32, widened to i64 before computing the rate.
The quotient truncates toward zero. The cached rate and offset are i64.
The final addition wraps as i64.

```sh
cargo +1.100.1 run --locked --example assemble -- examples/miniwasm-fixtures/guarded-rate.wat guarded-rate.wasm
cargo +1.100.1 run --locked --example miniwasm -- guarded-rate.wasm --fuel 14 --runs 1 -- 7 3 400 -11
cargo +1.100.1 run --locked --example miniwasm -- guarded-rate.wasm --fuel 7 --runs 1 -- 7 0 400 -11
```

| Arguments: sum, count, cached rate, offset | Expected i64 result | MiniWasm units |
| --- | ---: | ---: |
| `7 3 400 -11` | 2322 | 14 |
| `7 0 400 -11` | 389 | 7 |
| `-7 3 400 -11` | -2344 | 14 |
| `-2147483648 -1 0 0` | 2147483648000 | 14 |

These units count reached MiniWasm operations, including the matching
`end` and final Halt. Only the true arm reaches the `else` marker.
Compare the same module and arguments with the Wasmi reference for
result parity, not fuel or speed. This change adds no guest capabilities
and makes no change to the ToyBoxes runtime.

Both actual runners returned all four values on local Linux x86-64
with Rust 1.100.1 for the same 60-byte module (SHA-256
`59d641a78c4c5a6b73ab9be5103950abf2570ddd9f1c97a16854c955d43b6d20`).
With 13 or 6 MiniWasm units for the first two cases respectively,
the runner reported fuel exhaustion, not a return. The independent
tests also checked sliced resume, scalar i32, branch unwinding to
empty labels, and rejection of branches to result-typed `if` labels.

## Example: carry a cached reading out of a block

The [calibrated reading fixture](../examples/miniwasm-fixtures/calibrated-reading.wat)
applies a fixed gain of three to a live reading. If the health flag
is zero, `br_if 1` exits both blocks early and carries an already
calibrated cached reading to the continuation. If the flag is nonzero,
the branch is not taken and the inner block drops that unused cached
reading. The outer block instead returns the live calculation by
fallthrough. The offset below both block floors survives either path
and is added afterward. Multiplication and addition wrap as i64.

```sh
cargo +1.100.1 run --locked --example assemble -- examples/miniwasm-fixtures/calibrated-reading.wat calibrated-reading.wasm
cargo +1.100.1 run --locked --example miniwasm -- calibrated-reading.wasm --fuel 9 --runs 1 -- 240 510 -11 0
cargo +1.100.1 run --locked --example miniwasm -- calibrated-reading.wasm --fuel 15 --runs 1 -- 240 510 -11 1
cargo +1.100.1 run --locked --example miniwasm-reference -- calibrated-reading.wasm --fuel 100000 --runs 1 -- 240 510 -11 0
```

| Arguments: raw, cached, offset, healthy | Expected i64 result | Expected MiniWasm units |
| --- | ---: | ---: |
| `240 510 -11 0` | 499 | 9 |
| `240 510 -11 1` | 709 | 15 |
| `-20 510 7 -1` | -53 | 15 |

The taken branch skips both `end` operations; the fallthrough
executes both. The counts include Halt. On native Linux x86-64 with
Rust 1.100.1, both runners returned all three expected values for the
same 60-byte module. An 8-unit grant for the fallback or a 14-unit
grant for the first live case exhausted before return. The 24 focused
unit and conformance tests also checked i32 payload retention,
unconditional outward branches, zero grants, and sliced execution.
See the [preregistered gate](../research/miniwasm-result-block/preregister.md)
and [CLI receipt](../research/miniwasm-result-block/cli-proof.json).
Wasmi fuel is not comparable to MiniWasm instruction counts. No speed
was measured. This example uses no imports, memory or runtime capabilities.

## Example: convert a duration to seconds

The [duration fixture](../examples/miniwasm-fixtures/duration-seconds.wat)
uses `br_table` to choose minutes, hours or days from an i32 unit index.
The input and output are signed i64; multiplication wraps modulo 2^64.
Out-of-range indices, including negative indices interpreted as unsigned,
take the default branch and trap at an explicit `unreachable`. All four
destinations are explicit empty blocks.

```sh
cargo +1.100.1 run --locked --example assemble -- examples/miniwasm-fixtures/duration-seconds.wat duration-seconds.wasm
cargo +1.100.1 run --locked --example miniwasm -- duration-seconds.wasm --fuel 10 --runs 1 -- 2 0
```

| Arguments: duration, unit | Expected i64 result or trap | Expected MiniWasm units |
| --- | ---: | ---: |
| `2 0` | 120 | 10 |
| `-2 1` | -7200 | 10 |
| `2 2` | 172800 | 10 |
| `9223372036854775807 1` | -3600 | 10 |
| `2 -1` | unreachable | 7 |

The table dispatch is one reached operation. It skips the selected
block's `end`, and the handler's explicit `return` skips the synthetic
Halt. Both actual runners agreed on four returns and three default
traps with the same 78-byte module on Linux x86-64. Nine units on a
return path and six on a trap path exhausted before completing.
The focused suite passed 27 tests; the native decoded operation
remained 16 bytes with 8-byte alignment. See the
[preregistered gate](../research/miniwasm-br-table/preregister.md) and
[CLI receipt](../research/miniwasm-br-table/cli-proof.json).
Wasmi fuel counts are not comparable; no timings were taken.

## Example: accumulate heating degree-days

The [heating degree-days fixture](../examples/miniwasm-fixtures/heating-degree-days.wat)
adds one actual deficit per day from an integer synthetic annual
temperature curve. It exercises a finite loop up to 3,660 days at
unchanged state and validation limits. A loop branch keeps the enclosing
stack prefix and the loop frame but discards operands above that loop's
entry floor. Untaken conditional branches only consume their condition.
On normal `end`, the loop contributes one declared scalar result.

The same calculation can be written using an empty loop and a local
read after it. This is support for the existing result-loop bytecode
form, not new host capability or an optimization claim. See
[inputs, budgets and independent evidence](../research/miniwasm-result-loop/README.md).

## Comparison and adoption gate

Compare only the same reviewed Wasm bytes and signed integer inputs, in
isolated fresh processes and with the locked release toolchain. Report
executable bytes and peak process RSS as well as time to parse/prepare,
instantiate and run. Compare exact typed results and arithmetic trap
categories first. For the MiniWasm-specific resume checks, varying the
allowance partition must not change outcome or aggregate MiniWasm fuel.
Compare neither interpreter's fuel number to the other's as speed,
memory cost or a portability guarantee.

A meaningful specialization signal would be at least 30% less runner
binary size or 1 MiB less median process peak RSS with no more than
2× median execution time in the medium finite loop, after result/trap
conformance. Even if met, that justifies investigating a narrowly
scoped arithmetic runner; it is not a promotion gate for ToyBoxes.
To revisit a production backend would require a new design and
acceptance pass for ordinary valid Wasm, the existing typed host
imports, independent resource grants, lifecycle semantics, release
footprint, several host platforms and independent security review.
Keep the generic Wasmi default unchanged.

## Reproduce

Run from a checkout of this research checkpoint, with the locked
dependencies, official Rust 1.100.1 and a C compiler for the optional
Linux `wait4` measurement helper. No new dependency is required by
ToyBoxes itself. These commands use only reviewed local fixtures.

```sh
cargo +1.100.1 test --locked --example miniwasm --example miniwasm-reference
cargo +1.100.1 build --locked --release --example miniwasm --example miniwasm-reference

work="$(mktemp -d)"
cargo +1.100.1 run --locked --example assemble -- \
  examples/miniwasm-fixtures/rolling-checksum.wat "$work/rolling-checksum.wasm"

./target/release/examples/miniwasm "$work/rolling-checksum.wasm" \
  --fuel 100000 --runs 1 -- 12345 7

python3 scripts/bench-miniwasm.py \
  --mini target/release/examples/miniwasm \
  --reference target/release/examples/miniwasm-reference \
  --guest "$work/rolling-checksum.wasm" --arg 2026 --arg 100000 \
  --fuel 20000000 --runs 5 --rounds 21 \
  --expect-return=-610002929 --output "$work/medium.json"
```

The compiler is a development/measurement prerequisite, not a guest
execution requirement. The Linux comparison alternates both executables,
uses a clean child environment and a 128 MiB per-process virtual
address-space ceiling, and requires a supplied independent expected
result, trap or budget exhaustion. It records exact binary and module
hashes, raw results, process wall/CPU times and RSS, and each tool's
internal elapsed prepare/state/execute phases. Long tests report a
specified number of fresh VM invocations after one shared immutable
module preparation. Neither benchmark executable runs the normal
ToyBoxes scheduler, network features or managed pool.

## Result: keep Wasmi for the ToyBoxes runtime

These measurements describe the original benchmark executables below.
The subsequent Rust 1.90 compatibility fix changes the MiniWasm binary;
its performance was not remeasured.

Stripped GNU Linux x86-64 release examples, Rust 1.100.1, the repository's
release profile and locked dependencies:

| Runner | Bytes | SHA-256 |
| --- | ---: | --- |
| MiniWasm | 665,808 | `9bfeb8f9a104dab3c368e46a55ad20ed621f075d83e28437464f478e45716d22` |
| Wasmi-only reference | 1,431,376 | `3d24173ae7b49d72bb2fcc9f13f8805e13bf64a138304a916f073db471fed60a` |

The inspected WAT compiled reproducibly in this checkout: 100-byte
`rolling-checksum.wasm` SHA-256
`735d124d3a040ce0cb193ec6c62f32af383188bb1c0f05c96b7df0f2e196298d`;
90-byte `mix64.wasm`
`3788953bf44d1aa81cda67efe68412de53a00447fa4c21a613a32badd5dbc6d5`;
45-byte `sample-rate.wasm`
`c242613149cfb24d6e499a36978c3e2ed7b8f0cc9f8942387e551024ef617183`.
They are mathematical tool fixtures, not cryptographic routines.
Numeric local/label indices avoid the assembler's optional custom name
section; the prototype did not relax admission to make fixtures pass.

The 13 focused unit and conformance groups passed on this host.
They cover known typed values across the enabled scalar operator
families, arithmetic traps, ordinary control paths, partitions of
one or seven units versus a full grant, exact halt boundary, sticky
completion, two interleaved private VMs, and input shape/type limits.
Twelve valid but unsupported Wasm shapes were checked for refusal,
not executed. Clippy and formatting passed. The final lint-only
rewrite was rebuilt and both release executables matched the exact
measured hashes above.

All 78 fresh-process pairs (156 timed child invocations, eight
scenarios) matched the independent expected output or trap. The three
primary rolling rows used 21 alternating pairs each. The five smaller
controls used three pairs each: signed i64, signed delta, divide by zero,
signed overflow and finite-budget exhaustion. The rolling checksums
were `1998928772` at `run(12345, 7)` and `-610002929` at
`run(2026, 100000)`. MiniWasm's 1,400,016 IR steps on the latter are
not equivalent to Wasmi's 1,500,026 internal fuel units.

| Rolling fixture | Wall median / p95 ms, MiniWasm vs Wasmi | Child CPU median ms | Median process peak RSS KiB | Median execution per call |
| --- | ---: | ---: | ---: | ---: |
| Seven iterations, one call | 2.005 / 3.440 vs 2.068 / 2.702 | 1.009 vs 1.080 | 1,352 vs 1,844 | 1.753 vs 2.424 µs |
| Seven iterations, 1,000 fresh calls | 3.436 / 5.781 vs 3.179 / 5.187 | 2.310 vs 2.279 | 1,284 vs 1,896 | 1.014 vs 0.217 µs |
| 100,000 iterations, five fresh calls | 66.282 / 84.836 vs 6.333 / 6.893 | 64.851 vs 5.065 | 1,348 vs 1,844 | 12.602 vs 0.736 ms |

For the medium row, the median elapsed prepare phase was 31.668 vs
78.820 µs. The 53.5% smaller executable and roughly 0.5 MiB less
median peak RSS coexist with **17.1× slower median loop execution**.
That fails the specialization speed gate. The startup and short-path
figures measure these two examples, not comparative product CLI or
deployment performance; they omit the ToyBoxes pool and host capabilities.
No actual Altare, Discord, native Windows/macOS, or other-provider
tests were part of this evaluation.

Preserve MiniWasm as a reproducible independent prototype, not as a
default, optional production engine, or prospective Python runtime.
Further specialization would first need a real tightly constrained
arithmetic use case and a new throughput result. For the general
runtime, pursue measured Wasmi preparation and lifecycle bottlenecks
rather than expanding this prototype's guest authority.

A separate [warm execution study](miniwasm-warm.md) profiled the
post-MSRV MiniWasm and rejected a checked Binary stack optimization
after same-input regression measurements. No executor change followed.
