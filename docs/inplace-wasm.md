# In-place Wasm interpreter evaluation

This is a no-JIT research comparison, not a ToyBoxes engine setting. The
product CLI, SDK, Python guest and dependency lock are unchanged.

## Why test an in-place engine?

The current Wasmi engine validates guest code and translates it into an
internal instruction representation before execution. This separates
preparation from execution, but incurs a preparation cost. The DLR
interpreter validates bytecode and executes it in place with side tables, not
native code. The hypothesis is lower cold preparation and host memory,
possibly at a warm execution cost. Side tables and instance data still
consume memory.

Candidate pin: [dlr-wasm-interpreter 0.2.0](https://docs.rs/crate/dlr-wasm-interpreter/0.2.0)
and its official checked 0.2.0 wrapper. The crates.io index reports both as
non-yanked with Rust 1.87 minimum. Registry SHA-256:

| Crate | SHA-256 |
| --- | --- |
| dlr-wasm-interpreter | `0d34aa090e31eb7ef4afea874e6e0255e6b1dcf6e16ae58d63ce363e67fc3bc3` |
| dlr-wasm-interpreter-checked | `9ddedfe36e0a93f7fe3d789aded97f4e872e407652bd6d1ecbe6a5a08d1c606d` |

Both archives record [upstream revision
`1f028023`](https://github.com/DLR-FT/wasm-interpreter/tree/1f028023ef67502892bffd084173ba8dd2ef45c7),
dual MIT/Apache-2.0. The wrapper supplies store-address checks so research
runner code need not call the raw unsafe API. The reference is Wasmi 2.0.6,
the same version as ToyBoxes, in a standalone executable. Neither engine
has host imports in this experiment.

## Conditions before comparing timings

1. Both runners admit only reviewed local fixtures. Use the same core Wasm
   bytes and independent expected integer or trap, bounded arguments, no
   start section, no ambient grants and explicit finite fuel. The fixtures
   cover arithmetic, an ordinary loop, a fixed memory/table and a short
   copy; there is no need to accept arbitrary files.
2. Show exhaustion and continuation on a finite loop: multiple slices
   finish with the same result as a single grant in the same engine.
   A dropped continuation is not resumed. Check two fresh stores do not
   inherit each other's state. Verify the memory/table fixture and a normal
   checked trap. Never equate the engines' fuel units.
3. Measure the same pinned release build profile, compiler, fixture bytes
   and outputs. Separate fresh process wall, in-process preparation,
   instantiation, warm-call and child CPU measurements. Measure peak
   per-process RSS in fresh runs; a 128 MiB address-space bound applies to
   each child, not to a shared pool. Use paired order and report the
   distribution; tiny cold results are sensitive to process launch noise.
4. A production review needs equivalent policy, not only lower timings.
   Look for an actual meaningful cold/RSS improvement and a reasonable
   warm penalty (initial research screen: at least 20% lower cold
   preparation or 1 MiB lower median peak RSS, without warm CPU above
   2× on the selected loop). Absolute timings and longer realistic workloads
   matter before drawing a product conclusion.

## Known contract gaps

The DLR 0.2.0 source has resumable fuel, explicit stack limits, and a
distinct return to the embedder for a host call. That is not the same as
ToyBoxes' per-Store resource limiter and host ABI charging. In this release,
memory/table growth honors module declarations but has no Wasmi-equivalent
per-Store limiter hook. The default per-instruction configuration also
has zero variable byte/page/element weights. The controlled comparison
must set nonzero weights or omit those operations. Fuel is not a wall or
allocation guarantee; bulk operations finish atomically once authorized.
Keep the checked wrapper and fixed ceilings, and keep all host-call support
out of the runners.

A successful benchmark does not close import policy, pre-allocation limits,
per-turn and terminal fuel reporting, platform testing or dependency review.
The proof does not run PocketPy, CPython, Altare or a Discord bot. If the
missing resource and accounting controls are independently required for
integration, reject a product switch regardless of timing.

## Reproduce the controlled comparison

On Linux x86-64, build from this checkout with Rust 1.100.1 and a new private
directory. The locked dependencies must already be cached for `--offline`.
These commands build the separate research workspace, not the product CLI.

```sh
cd /path/to/ToyBoxes
work=$(mktemp -d /tmp/toyboxes-inplace.XXXXXXXX)
export CARGO_TARGET_DIR="$work/target"
lab=research/inplace-wasm
cargo +1.100.1 test --manifest-path "$lab/Cargo.toml" --offline --locked --all-features
cargo +1.100.1 build --manifest-path "$lab/Cargo.toml" --offline --locked --all-features --release
dlr="$work/target/release/inplace-dlr"
wasmi="$work/target/release/inplace-wasmi"
fixtures=$(dirname "$(find "$work/target/release/build" -name rolling-checksum.wasm -print -quit)")
hash() { sha256sum "$1" | awk '{print $1}'; }
python3 "$lab/check-conformance.py" \
  --dlr "$dlr" --dlr-sha256 "$(hash "$dlr")" \
  --wasmi "$wasmi" --wasmi-sha256 "$(hash "$wasmi")" --fixtures "$fixtures"
cc -std=c11 -Os scripts/bench-rss.c -o "$work/bench-rss"
python3 "$lab/bench.py" \
  --dlr "$dlr" --dlr-sha256 "$(hash "$dlr")" \
  --wasmi "$wasmi" --wasmi-sha256 "$(hash "$wasmi")" \
  --rss-helper "$work/bench-rss" --rss-helper-sha256 "$(hash "$work/bench-rss")" \
  --fixture-dir "$fixtures" --rustc-version "$(rustc +1.100.1 --version)" \
  --rounds 21 --output "$work/results.json"
```

The raw Wasm used by both executables is assembled from the three reviewed
WAT sources at build time and verified by its digest before comparison.
There is no runtime path to a user-supplied Wasm file. The harness checks
observable outcomes before measuring. Its caps are experimental, including
DLR's value and call stack counts; they should not be treated as byte-for-byte
or instruction-for-instruction equivalents of the configured Wasmi caps.

## Verified conformance

The two separated stripped Linux x86-64 executables were built together from
the nested lock with Rust 1.100.1; the four focused Rust tests also passed
with 1.90.0. These sizes include the standalone harnesses, Rust libraries
and fixtures. They are not engine library sizes or ToyBoxes CLI sizes.

| Runner | File bytes | SHA-256 |
| --- | ---: | --- |
| DLR | 663,272 | `8fffbcad9b0cc7106077642721f4875ea1f13987382b2efd1cb1981f5c2b2de4` |
| Wasmi | 1,439,072 | `04f2da28b04e9321393c4d4a7ed39b81f9a70380a49aa184fc5053edcf0aec36` |

Independent QA passed 22 execution/terminal checks and 11 argument refusals
per runner. A finite 1,024-step checksum workload returned `1492937559`
with large and sliced grants. The 127-unit slice exercised 169 DLR and 177
Wasmi suspensions; this does not compare equivalent fuel units. A 31-unit
lifetime cap exhausted the first call with zero completed calls. An ordinary
uninitialized table slot trapped before updating state. Two calls to a warm
store returned `275, 434`; two fresh stores each returned `275`. The Rust
checks also verify dropping an abandoned store and that this ordinary trap
does not alter the next state-window result.

## Paired performance results

Linux x86-64, kernel 6.18.64, exact executables above. For each profile, 21
adjacent fresh-process pairs rotated AB/BA, 252 measured children in total.
The independent expected return and repeated-state checksum matched on all
launches. Each child had a 128 MiB Linux address-space cap. No OS cache flush,
process group limit or platform/provider throughput is inferred.

Cold means a new process, one load, one fresh store and one call; only the
prepare column excludes instance and call work. Values in each pair are
**DLR / Wasmi**, medians unless marked p95.

| Cold fixture | Prepare (µs) | Instantiate (µs) | Process wall (ms) | Wall p95 (ms) | Peak RSS (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Calibrate | 17.836 / 109.943 | 3.596 / 5.368 | 2.155 / 2.499 | 3.518 / 4.301 | 1,264 / 1,876 |
| Rolling checksum | 17.746 / 120.659 | 3.936 / 6.300 | 10.113 / 3.010 | 17.772 / 4.855 | 1,300 / 1,868 |
| State window | 22.924 / 137.794 | 31.547 / 30.765 | 2.598 / 2.683 | 3.891 / 4.459 | 1,324 / 2,008 |

Warm means one child prepares one store and repeats calls on it. Child CPU
below includes setup and all calls; execute wall is separately measured
around execution, divided by calls. The checksums include every return,
including the state changes in the window workload.

| Warm fixture | Calls | Child CPU (ms) | Execute wall per call | Peak RSS (KiB) |
| --- | ---: | ---: | ---: | ---: |
| Calibrate | 4,096 | 3.163 / 2.179 | 0.471 / 0.188 µs | 1,252 / 1,880 |
| Rolling checksum, 50,000 iterations | 16 | 123.057 / 8.624 | 7.598 / 0.460 ms | 1,300 / 1,868 |
| State window | 4,096 | 3.830 / 2.411 | 0.563 / 0.212 µs | 1,324 / 1,996 |

DLR reduced cold preparation by about 84–85% in these small fixtures. Its
whole stripped runner was about 54% smaller, and measured cold peak RSS
medians were 568–684 KiB lower. Preparation was only part of cold elapsed
time: the rolling fixture still took longer end to end on DLR. Its warm
median child CPU for that loop was **14.27× Wasmi**, with in-run execute
wall per call **16.51×**. Thus the cold preparation test passes, but the
warm CPU screen fails. Keep Wasmi as the production engine; the footprint
trade-off may interest strictly short workloads but is not an adoption
recommendation. This does not isolate engine code size or all causes of
memory usage.

Raw paired run SHA-256:
`fd5b9236bf9befcce1acdcf8a9ef577a7167d03a9f0499783b1a2140fe86a2ba`.
Functional run SHA-256:
`2f9b952f64e50ef60f5216460dcc81c05e62abfee35475c95be5a635399655a3`.
