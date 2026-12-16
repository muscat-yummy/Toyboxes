# Paired CLI benchmark

For a code-only comparison, build baseline and candidate with the same
target, toolchain, release options and embedded Python guest. Pass the
two trusted binaries explicitly. Build outputs and results should stay
outside tracked source paths until reviewed. The benchmark does not build
ToyBoxes, contact a provider or run any remote fixture.

From the source tree on Linux, with Python 3.11+ and a C compiler:

```sh
python3 scripts/bench-compare.py \
  --baseline /path/to/baseline/toyboxes \
  --candidate /path/to/candidate/toyboxes \
  --guest examples/python/main.py \
  --rounds 21 --output comparison.json
```

The script requires a new output file. Repeat with
`--guest examples/python/csv_report.py` for two CSV-capable builds or
`--guest examples/hello.wasm` for Wasm, changing the output filename.
The default Python JSON job prints `Above 30 : [33, 37]` followed by a
newline. If both paths point to the same binary the run estimates noise,
not an optimization. Historical binaries with different guest builds
are context, not a causal control.

To compare two builds with exactly the same explicitly selected interpreter,
pass `--python-pack /path/to/reviewed.wasm` with a `.py` workload. The
driver stages a bounded local copy, sets the existing
`TOYBOXES_PYTHON` override only for the timed cases, and records its bytes
and digest. It never searches for a host Python or downloads a runtime.
The separate Wasm lifecycle checks do not receive an override.

Use `--require-parity` for an automated gate. It writes the same result
file and returns nonzero if any workload fails, logs/fuel disagree, or
the lifecycle checks fail. Comparisons with an older guest that
intentionally changes fuel should be labeled historical, not run as a
causal pass gate.

## Test and timing scope

Each pair runs one build and then the other. Pair order reverses each
round. Cases are a fresh `run` and fresh managed batches of 1, 2, 4 and
8 jobs. By default each box reserves 10 MiB, 32 KiB storage, 250 millicores
and 100 million lifetime fuel. The largest pool reserves 80 MiB logical
memory. A C helper sets a 128 MiB **address-space ceiling per CLI
process** and uses `wait4` to capture its user+system CPU and peak RSS.
That ceiling does not limit the benchmark, all processes together or a
hosting account. Guests of a batch share one foreground CLI process.

The command time includes launch, admission, translation, guest
execution, scheduling and report persistence. Registration is the
separate setup time. Reservation recovery is checked after the command
and is not timed as guest work. Fresh processes and directories do not
mean cold OS caches. Use separate instrumentation to isolate translation.

## Read the JSON

- Compare exact binary and guest SHA-256 values before interpreting timing
  or RSS. The report records raw samples in launch order, median and
  nearest-rank p95 wall time, median child CPU microseconds, median peak
  RSS and maximum peak RSS. With few rounds, p95 is near the maximum and should not be treated
  as a reliable tail latency estimate.
- Confirm `all_trials_succeeded`, `same_successful_logs_and_fuel` and
  `lifecycle_gate_passed` before interpreting improvements. A failed
  case keeps its stage and any available measurements, but has no
  success-only summary. The log bodies are recorded only as byte
  length and SHA-256 in the comparison JSON.
- The separate lifecycle checks stop one of two running peers without
  stopping the other, return the pool to idle and restart a completed
  registration for a fresh successful run. These are behavior checks,
  not cancellation latency benchmarks. Filesystem crash recovery and
  admission edge cases continue to use the separate Rust tests.

No install, release packaging or product CLI flags are changed.

## Local observation: batch-local PocketPy preparation

On Linux x86-64, the following pair compared release CLI binaries of
the same embedding configuration using the same 425-byte
`examples/python/main.py`. There were 21 samples per build in each case.

| Input | SHA-256 |
| --- | --- |
| Baseline CLI (2,317,576 bytes) | `bd9c8c881e0822aee04d3762c3a2dd65a15b0151f08d34af527af5ec7b06611f` |
| Preparation candidate CLI (2,317,640 bytes) | `9c2ab30371a35d066c3d8f4791ff84e50df40ae8ceef1c1f1fb63f4ca9334b48` |
| Guest script | `177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5` |

Each pair below reads baseline → candidate. CPU and RSS cells are
medians; RSS is each CLI process's high-water measurement.

| Case | Median wall (ms) | p95 wall (ms) | Child CPU (ms) | Peak RSS (KiB) |
| --- | ---: | ---: | ---: | ---: |
| One-shot | 274.033 → 273.862 | 279.782 → 286.559 | 22.392 → 23.160 | 5,440 → 5,400 |
| Managed 1 | 273.335 → 272.844 | 287.151 → 298.301 | 22.550 → 22.741 | 5,448 → 5,404 |
| Managed 2 | 287.079 → 273.017 | 298.703 → 279.831 | 44.318 → 28.483 | 8,396 → 6,684 |
| Managed 4 | 308.826 → 274.168 | 328.775 → 284.367 | 80.184 → 42.204 | 13,768 → 9,372 |
| Managed 8 | 362.146 → 276.378 | 393.911 → 281.998 | 164.979 → 67.104 | 24,520 → 14,620 |

All 210 command samples finished with the same expected log and
15,615,749 fuel per guest. Both builds passed separate selective-stop
and restart checks, and every batch returned its full reservations.
The maximum observed RSS at 4 jobs was 13,820 → 9,436 KiB, and at 8
jobs was 24,524 → 14,684 KiB. These observations clear the planned
local RSS and singleton latency screening thresholds for this fixture.
They do not establish a provider-wide memory limit or platform-wide
speedup. This end-to-end run does not isolate translation costs.
