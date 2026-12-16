# MiniWasm warm execution study

No changes to ToyBoxes' Wasmi runtime or default. The starting point is
the exact [Rust 1.90-compatible research source](https://github.com/muscat-yummy/ToyBoxes/commit/b3925634b3b700af198a22039d2617985736302a),
not the earlier binary used for the [historical Wasmi comparison](miniwasm.md).
[The thresholds](miniwasm-warm-prereg.md) were written before measuring.

## Native sampled location, not a replacement performance baseline

The ordinary release runner rebuilt byte-for-byte with Rust 1.100.1
(commit `20ddd01716a87c0fcf06ae4752d85a4abc15bcdf`): 665,776 bytes,
SHA-256 `93ba9d059e10bb423cbac478c3dcb1e18dca4ce0d3785adec36f39bc861dbece`.
For sampling only, a **different** x86-64 Linux build retained debug
symbols, used the same ThinLTO/size optimization, and asked the C linker
driver to link gprof startup support. Its SHA-256 was
`2c21d3993a8f9bdd238caf2c3679219a18f3f5a32b6e9a7e816b9146e42f3e42`.
No clock or code instrumentation was put into the ordinary timed release.

On the exact 100-byte rolling module `735d124d…`, GNU gprof 2.44
sampled one profiled process executing 512 fresh VM invocations after one
prepare. Each returned `i32 -610002929` using 1,400,016 MiniWasm steps.
The flat histogram accounted for 550 10-ms samples:

| Symbol bucket | Samples | Share |
| --- | ---: | ---: |
| Inlined runner/dispatch closure | 227 | 41.27% |
| Typed `Vm::i32` stack read | 124 | 22.55% |
| `Vm::peek` | 121 | 22.00% |
| `Vm::active` label/floor lookup | 70 | 12.73% |
| `Vm::i64` and `Vm::branch` | 8 | 1.45% combined |

The three stack/floor-related symbol buckets account for approximately
57% of sampled program counters. They are shared
across multiple operations. Inlining and symbol attribution mean the
table does not resolve total dispatch versus individual op costs or
time solely inside Binary. The separate profile runner reported about
5.69 s in execute, 0.84 ms total instance creation and 35 µs prepare;
that establishes the warm focus for this sample, not a benchmark of
profile instrumentation. The symbolized runner used a 128 MiB per-process
address-space ceiling and no live guest I/O.


For the optional symbol experiment, build in a separate target directory
from the exact parent source. Keep its record separate from normal runs:

```sh
CARGO_PROFILE_RELEASE_STRIP=none CARGO_PROFILE_RELEASE_DEBUG=1 \
RUSTFLAGS="-C link-arg=-pg" \
cargo +1.100.1 build --release --locked --example miniwasm \
  --target-dir /path/to/profile-build
# Run from a new directory: the profiler writes gmon.out there.
prlimit --as=134217728:134217728 -- \
  /path/to/profile-build/release/examples/miniwasm \
  /path/to/pinned/rolling-checksum.wasm --fuel 1500000 --runs 512 -- 2026 100000
gprof -bp /path/to/profile-build/release/examples/miniwasm gmon.out
```

Neither gprof nor the C profiler startup is a dependency of the normal
MiniWasm or ToyBoxes binary.

## Same-binary sensitivity control

The 21 alternating pairs of fresh stock runner processes used five
fresh VMs per child and no profiling instrumentation. The bounded
control has one deliberate semantic change: loop XOR and multiplication
become `drop`; stack-height changes, loop count, and total reached
operations are the same. It returned the independent initial digest
`-2128831953`, not the real checksum. The full control Wasm digest is
recorded by the harness; both shapes are admitted without policy changes.

| Metric across 21 pairs | Original median | Control median | Median within-pair change |
| --- | ---: | ---: | ---: |
| Execute elapsed, five calls | 57.170 ms | 47.568 ms | −17.59% |
| Whole child CPU | 57.950 ms | 48.443 ms | −17.29% |
| Per-process peak RSS | 1,312 KiB | 1,304 KiB | 0 KiB |

Both timing screens exceed 8%; the control was faster in 20 of 21
pairs for each shown timing. This changes which instructions run, so
the numbers are not a same-input performance comparison, a claim about
the cost of stack checks alone, or a promised speedup.

```sh
python3 scripts/bench-miniwasm-warm.py sensitivity \
  --baseline /path/to/exact/baseline \
  --baseline-sha256 93ba9d059e10bb423cbac478c3dcb1e18dca4ce0d3785adec36f39bc861dbece \
  --fixtures-dir /path/to/pinned/assembled-fixtures \
  --rounds 21 --output /path/to/new/sensitivity.json
```

The harness checks exact fixture hashes, answers, traps and IR counts
before summarizing the observed pairs. It uses the same Linux wait4
helper as the earlier study, one fresh process per sample and one
external 128 MiB address-space cap per child. No host memory, provider
latency or security claim follows.

## Reached operations and the implementation decision

An isolated [count-only patch](miniwasm-warm-count.patch), applied to
the exact parent in a disposable checkout, counted reached IR operations
after each normal fuel reservation. Its instrumented executable returned
the same result and exactly 1,400,016 fuel in an untimed invocation.

| Class | Reached | Share |
| --- | ---: | ---: |
| Transfers, constants and locals | 800,007 | 57.14% |
| Binary i32 | 300,001 | 21.43% |
| Control flow | 200,006 | 14.29% |
| Unary | 100,001 | 7.14% |
| Compare i32 | 1 | <0.01% |
| All other classes | 0 | 0% |

This confirmed the 20% operation gate for Binary and **not** Compare.
The shared stack hot paths and the paired substitution screen together
justify trying one checked Binary fast path. The operation counts above
are not sampled CPU shares. The patch is deliberately unapplied to the
normal runner and must not be used for timing.

## Same-input candidate: reject

The [unapplied candidate and regression tests](miniwasm-warm-candidate.patch)
touch only the example. They take one checked view of two operands
above the current label's floor, use the existing signed/unsigned and
wrapping arithmetic, and replace the left slot on success. On an
arithmetic trap they consume both operands as before. If the shape or
operand types do not match, the old right-then-left checked path still
determines the internal failure. No changes to `advance`, fuel
precharging, Compare, branch structure, decoding, imports or caps.
The candidate release was 666,128 bytes, SHA-256
`8ad9e8f6f688b8235cfe06df66c30e074af2e0c3d1de77f95f3bf7aaf3ce6474`.

Independent Linux QA rebuilt and passed the same 16/16 focused tests
on both source variants with Rust 1.100.1. The candidate also passed
16/16 with Rust 1.90.0. The new cases check held operands just above a nested
label's floor, fixed expected values for both operand orders and widths,
exact no-grant/one-instruction arithmetic trap boundaries, and
persistent terminal or private fresh execution. The existing metering,
ordinary typed value, explicit trap and refused-shape checks also
remained green.

The only timed candidate series comprised 21 alternating pairs for each
of four cases (168 fresh children). Unlike the earlier sensitivity
control, **all pairs used identical Wasm bytes, arguments, execution
counts, grant and outcomes**, including MiniWasm fuel.

| Case | Within-pair median execute change | Within-pair median whole-child CPU change | Within-pair median launch-to-exit change |
| --- | ---: | ---: | ---: |
| Rolling checksum ×5 | +5.70% | +5.74% | +4.75% |
| Signed i64 mix ×4,096 | +5.39% | +2.70% | −1.26% |
| Cold signed sample ×1 | +5.99% | −14.17% | −9.01% |
| Cold ordinary divide-by-zero ×1 | −1.50% | +2.65% | +2.87% |

For the primary rolling case median per-call elapsed execute rose
**11.303 → 12.415 ms**; five-call totals were 56.516 → 62.075 ms
(p95 66.470 → 68.619 ms). Median whole-child CPU rose
57.841 → 63.509 ms (p95 68.497 → 69.587 ms). Only 6 of 21 pairs were
faster in execute and 7 of 21 in CPU. Median peak RSS rose 1,304 →
1,320 KiB; the runner grew 352 bytes (+0.053%). Both footprint guards
passed, but neither performance gate did. The warmed i64 execute
marginal medians rose 0.816 → 0.902 ms over all 4,096 calls, about
+10.5%, while p95 fell 1.143 → 1.127 ms; the paired median and dispersion
make these short controls sensitive to the measurement protocol. Cold process startup
is millisecond-scale and does not establish a sustained speed change.
The two fixed output cases and ordinary trap retained their exact
MiniWasm budgets and results.

Retain the original MiniWasm implementation. A fast path may do less
conceptual stack work without executing faster after optimization and
dispatch; this experiment does not isolate the precise reason for the
regression. There was no second variant or rerun after the gate failed.
Do not extrapolate to other workloads or replace Wasmi in ToyBoxes.

For reproduction, apply the candidate patch in a **separate disposable
checkout** at the exact parent, run the same conformance on both trees
(the baseline can apply just the test file using `git apply --include=examples/miniwasm/conformance.rs`),
then build and run the separately pinned candidate:

```sh
python3 scripts/bench-miniwasm-warm.py candidate \
  --baseline /path/to/exact/baseline \
  --baseline-sha256 93ba9d059e10bb423cbac478c3dcb1e18dca4ce0d3785adec36f39bc861dbece \
  --candidate /path/to/exact/candidate \
  --candidate-sha256 8ad9e8f6f688b8235cfe06df66c30e074af2e0c3d1de77f95f3bf7aaf3ce6474 \
  --fixtures-dir /path/to/pinned/assembled-fixtures \
  --rounds 21 --output /path/to/new/candidate.json
```

A new performance proposal should first separate ordinary release
generated code for dispatch, value tags and floor checks on a real
workload, rather than carrying this rejected two-slot shortcut into
the runtime. The historical MiniWasm versus Wasmi result is unchanged.
