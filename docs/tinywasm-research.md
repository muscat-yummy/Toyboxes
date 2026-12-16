# TinyWasm research: allocation limits and cooperative execution

This comparison is separate from the ToyBoxes runtime and from the
[earlier DLR measurement](inplace-wasm.md). It uses known local fixtures
only. There is no engine option, production dependency, Python/WASI
compatibility claim or ability to run arbitrary modules.

## Pin and compatibility

The stable 0.11.0 archives from the official registry all record upstream
[commit `fa7b34fb`](https://github.com/explodingcamera/tinywasm/tree/fa7b34fb0ad7fe8afa7e78af712a40c209923eb2)
and dual MIT/Apache-2.0 terms. All three archive contents matched their
registry checksums; the research build uses stable Rust 1.100.1.

| Crate | Pinned SHA-256 |
| --- | --- |
| tinywasm 0.11.0 | `37a41f21be55cc0355ef8214b7ef0073bfcbb278e167b34c00c8871a3ddb2aab` |
| tinywasm-parser 0.11.0 | `2d5bc5ee2c23a13719229d44c4d29fc7ab05afbe681e93321706c38cbabe30a6` |
| tinywasm-types 0.11.0 | `7b3d3028b2a4a53ba573d1d10490b5eae5e3db28566d8a154c92d91c1b1e6113` |

The published releases declare Rust **1.98** minimum. The current ToyBoxes
MSRV is **1.90**; neither bumping it nor using an older TinyWasm version to
evade this gate is part of this study. The comparison uses the stable
interpreter, no native compilation of guests, no archive input, no host
imports and no guest SIMD. It does not enable the optional `simd-x86`
accelerator. The pinned parser itself enables generic SIMD decoding in its
wasmparser dependency; that is not a grant to execute a SIMD fixture.

## What to test

- Run the same three compiled-in calibration, rolling checksum and
  memory/table-window fixtures as the DLR/Wasmi comparison. Compare typed
  results, a normal trap and fresh state; keep the Wasmi reference binary
  and fixture bytes pinned. Compare cold preparation, per-process peak
  RSS and warm execution on the same host after conformance. Use the same
  exploratory screen as the DLR comparison: at least 20% lower cold
  preparation or 1 MiB lower median peak RSS, with warm loop child CPU
  at most 2× Wasmi. These are runner measurements, not product gates.
- TinyWasm's [public continuation
  API](https://docs.rs/tinywasm/0.11.0/tinywasm/struct.FuncExecution.html)
  is cooperative. It may execute past a requested grant before noticing
  it at a polling interval, and does not report an exact consumed or
  remaining balance. Test a known finite loop across one large and several
  small requests; verify the expected result and abandoning a suspended
  Store. Cap the number and sum of requests, and never report those
  requested amounts as debited fuel or a strict per-turn limit.
- In a separate ordinary growth fixture, test the
  [ResourceLimiter](https://docs.rs/tinywasm/0.11.0/tinywasm/trait.ResourceLimiter.html)
  before allocation and at later growth, using one new engine/store for
  each trial and a small fixed callback record. Test an initial denial,
  permitted growth, a host quota denial, unchanged page count after
  denial and independently fresh state. Track reported sizes in bytes,
  not process RSS or allocator capacity. Compare host quota versus declared
  maximum rather than labeling every `memory.grow` refusal a host event.

The release's parser validates Wasm but the public parser options are not a
replacement for ToyBoxes' format and size preflight. This harness accepts
only the fixed exercised fixtures. TinyWasm's engine-level limiter has no
Store identifier or allocator-release callback; it should not be treated as
a ready drop-in for per-Store managed accounting. A host memory hook is
useful but does not close the fuel reporting, scheduler or platform gates.

## Reproduce

Use existing locked dependency caches for the offline commands. Build both
research workspaces with the same pinned toolchain in a new private target
directory, on Linux x86-64:

```sh
cd /path/to/ToyBoxes
work=$(mktemp -d /tmp/toyboxes-tinywasm.XXXXXXXX)
export CARGO_TARGET_DIR="$work/target"
candidate=research/tinywasm
reference=research/inplace-wasm
cargo +1.100.1 test --offline --locked --manifest-path "$candidate/Cargo.toml"
cargo +1.100.1 build --offline --locked --manifest-path "$candidate/Cargo.toml" --release
cargo +1.100.1 build --offline --locked --manifest-path "$reference/Cargo.toml" --all-features --release
tinywasm="$work/target/release/inplace-tinywasm"
wasmi="$work/target/release/inplace-wasmi"
growth=$(find "$work/target/release/build" -name grow.wasm -print -quit)
fixtures=$(dirname "$growth")
hash() { sha256sum "$1" | awk '{print $1}'; }
python3 "$candidate/check-conformance.py" \
  --tinywasm "$tinywasm" --tinywasm-sha256 "$(hash "$tinywasm")" \
  --wasmi "$wasmi" --wasmi-sha256 "$(hash "$wasmi")" \
  --fixtures "$fixtures" --growth-fixture "$growth"
cc -std=c11 -Os scripts/bench-rss.c -o "$work/bench-rss"
python3 "$reference/bench.py" \
  --tinywasm "$tinywasm" --tinywasm-sha256 "$(hash "$tinywasm")" \
  --wasmi "$wasmi" --wasmi-sha256 "$(hash "$wasmi")" \
  --rss-helper "$work/bench-rss" --rss-helper-sha256 "$(hash "$work/bench-rss")" \
  --fixture-dir "$fixtures" --rustc-version "$(rustc +1.100.1 --version)" \
  --rounds 21 --output "$work/results.json"
```

The conformance runner defaults to the exact Wasmi reference hash recorded
in the DLR checkpoint if no reference hash is given. For a local rebuild,
explicitly pass its hash as above; different bytes yield a new comparison,
not the recorded one. Only review trusted artifacts. The timing script
does not mix the untimed growth or cooperative slice tests into the matched
results. Both compared runtimes get the same finite execution tasks, not
equivalent fuel granted by the host.

## Verified behavior

The stripped candidate was 1,806,480 bytes, SHA-256
`38e6f07f1ba68885da764c6a787ae1d15096c7f4f56208e3ae4a040f7f03fff5`.
The unchanged Wasmi reference was 1,439,072 bytes, SHA-256
`04f2da28b04e9321393c4d4a7ed39b81f9a70380a49aa184fc5053edcf0aec36`.
That is about 25.5% more bytes for the TinyWasm runner, not an
engine-only or ToyBoxes CLI size comparison. Three focused Rust tests passed.

Independent QA checked 9 common/budget cases, 8 allocation/growth cases
and 6 invalid invocations. The finite 1,024-iteration checksum returned the
same value with a full requested budget and multiple 127-unit requests.
The latter took 72 suspensions and requested 9,271 units in all; measured
consumption is unknown. A total request cap of 31 across five requests
stopped the first call before any of three planned calls completed. A fresh
Store then ran successfully. This is evidence of cooperative abandonment,
not of a strict 31-operator lifetime.

The growth fixture declares an initial one-page, maximum three-page memory:

| Host cap | Observed result |
| --- | --- |
| 0 pages | One initial denial; no guest call or fuel request. |
| 1 page | Initial page allowed; growth refused normally. |
| 2 pages | Growth to two pages allowed, then two requests refused by the host hook. |
| 3 pages | Growth to two then three pages allowed; the next request hit the module limit without a host denial callback. |

The guest checked its own page count after each refused grow; successful
subsequent calls and fresh stores retained the expected separate state. The
limiter saw pre-allocation/growth requests, not allocator capacity or
process memory. Independent functional JSON SHA-256:
`5dad84cbd0aca3f5508efcef0e397ab79a2b2a7b184f9807b83173c10d10708f`.

## Paired timings and decision

Same sealed three fixture binaries and Wasmi reference as the DLR study.
Rust 1.100.1, Linux x86-64, per-child 128 MiB address-space cap. Twenty-one
adjacent alternating pairs per profile; 252 children in all. Each output
and checksum matched. Estimates are for these precise executables and this
host; no provider, throughput or memory-limit guarantee follows.

Pairs below are **TinyWasm / Wasmi**. Rows are medians except the marked p95.

| Cold fixture | Prepare (µs) | Instantiate (µs) | Process wall (ms) | Wall p95 (ms) | Peak RSS (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Calibrate | 76.114 / 93.491 | 18.918 / 4.607 | 1.974 / 2.215 | 2.612 / 3.436 | 2,088 / 1,880 |
| Rolling checksum | 95.675 / 118.338 | 23.455 / 5.869 | 4.002 / 2.665 | 5.760 / 3.954 | 2,088 / 1,868 |
| State window | 115.604 / 111.668 | 40.071 / 26.861 | 2.189 / 2.180 | 2.751 / 2.557 | 2,216 / 1,980 |

| Warm fixture | Calls | Child CPU (ms, includes setup) | Execute wall per call |
| --- | ---: | ---: | ---: |
| Calibrate | 4,096 | 2.316 / 1.848 | 0.248 / 0.157 µs |
| Rolling checksum, 50,000 iterations | 16 | 30.218 / 8.148 | 1.794 / 0.436 ms |
| State window | 4,096 | 2.558 / 1.986 | 0.311 / 0.183 µs |

Cold preparation decreased by 18.6% and 19.2% on the first two fixtures,
below the 20% screen, and increased by 3.5% on the state window. Peak
RSS did not decrease. The rolling workload used **3.71×** Wasmi's median
child CPU, failing the two-times screen. TinyWasm produced the expected
results and demonstrated the resource hook that DLR lacks, but **do not
adopt it** here: the measured costs are unfavorable, the cooperative
metering contract differs and it raises the minimum Rust version.

The next measured question is smaller: after ToyBoxes already shares eager
translation for the exact embedded Python module, how much CPU remains in
scanning the same shape for every job? Measure that phase before proposing
reuse. Any future reuse must remain batch-local, preserve each job's own
memory policy, and never generalize to external modules.

Raw paired run SHA-256:
`dddd0c2da6d0920c1e229a2700f4c0716b2f0e793b9e143fe745e01e752e66d7`.
