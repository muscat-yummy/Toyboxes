# Where a mixed raw-Wasm batch spends time

This is a local measurement of the [exact reviewed parent](https://github.com/muscat-yummy/ToyBoxes/commit/08d7479e7906ebfe9cffbd76e66e4942b88de1ec),
not a new engine, cache, release or product change. The
[preregistered screen](../research/wasm-phases/preregistration.md) was at
least **1 ms and 20% of the same foreground run** for one disjoint,
actionable phase in the repeated mixed batch. A phase can clear that
screen without proving an improvement is possible.

## Work and acceptance

The new short station report computes counts, extrema, sums, temperature
bins and a weighted checksum over 16,128 synthetic readings. It has a
fixed one-page memory, actually reads its 32,256 bytes of samples,
and calls the existing log capability once. Its 33,218-byte module
used 828,332 fuel and returned this independently checked 128-byte line:

```json
{"count":16128,"sum_tenths":537685,"min_tenths":-78,"max_tenths":165,"bins":[5661,4067,3737,2663],"weighted_tenths":4427045701}
```

The stock 276-byte receipt module uses explicit environment, private
write/read and one log. It used 327 fuel, with a distinct nine-byte
batch identifier for each job. We ran one of each as controls, and four
of each together for the primary eight-job workload. Each guest had
8 MiB logical memory, 250 millicores and unchanged default fuel. Only
receipts had 4 KiB private storage. Both modules used the existing Wasmi
non-JIT runtime; no host permission was added.

The probe used a locked, release-style Slim test executable on
unprivileged x86-64 GNU/Linux under an external 128 MiB address-space
ceiling per child. In each process the first start used a fresh owned
pool already provisioned off the clock. The repeat used the same pool
and process after success; it still created fresh guests and compiled
their raw Wasm again. Neither label asserts a cold disk cache or an
engine cache. Each case had 21 alternating probe-on/off pairs (126
fresh processes, 252 measured starts and 840 successful guest reports).
All matched exact named return
logs and fuel, committed successful rows, unchanged capacities, freed
lease handles and zero use. Nested timestamp accounting was checked in
every probe-on sample.

## Finding

The largest actionable disjoint phase was **Engine construction plus
Wasmi Module validation and eager translation**. There were eight
calls per mixed batch. Median elapsed was 6.217 ms in the first
start and **6.527 ms in the repeat**, respectively 24.54% and 24.51%
of the same trial's foreground time. The repeat crossed both gates in
19 of 21 profiled trials. The repeat phase's observed minimum/median/p95
was 0.290/6.527/9.135 ms; the broad range matters.

| Mixed eight, repeated | Median elapsed | Median share of the same run |
| --- | ---: | ---: |
| Catalog admission, including its lock and commit | 1.037 ms | 3.94% |
| Raw entry read | 0.162 ms | 0.63% |
| Spec and shape preflight | 0.040 ms | 0.14% |
| Engine + Module validation/eager translation | 6.527 ms | 24.51% |
| Fresh Store/linker/instantiation | 2.136 ms | 8.10% |
| Active turns, including ordinary host effects | 2.933 ms | 11.07% |
| Completion transactions | 2.407 ms | 9.00% |
| Observed scheduler sleeps | 8.788 ms | 32.52% |

These are separate medians of disjoint segments and shares; they
do not add up to one actual trial. Residual work is not in the table.
Observed sleeps are elapsed pacing time, not CPU or parser work. The
whole repeated mixed run median/p95 was 26.923/31.794 ms with the
probe and 25.837/31.099 ms without recording. The median paired probe
overhead was +3.92%; individual differences were broad (−50.09% to
+28.47%, with nine of 21 over +5%). This screen suggests where to
measure next, not an exact capacity estimate. Both arms were the same
test executable; the inactive arm still had inactive probe checks.

Receipt-only repeat foreground/compile medians were 2.024/0.768 ms.
Station-only was 14.298/0.700 ms, including 11.977 ms median actual
sleep. Neither single-job control's compilation passed the absolute
1 ms gate. On this host and workload, saving a small part of entry
reads or preflight is not the next performance target.

A separate **uninstrumented** stock Slim observation used seven new
homes and two fresh CLI processes on each home. Its first/second mixed
start medians were 15.808/15.906 ms elapsed, 4.596/4.511 ms child CPU,
and 2,912/2,864 KiB process peak RSS. Elapsed p95 was 20.528/16.346 ms.
All 14 starts returned the same exact guest reports and released the
pool. That is an end-to-end observation for this CLI and host, not stage
attribution; do not transfer the test binary's percentages to it or
read either memory figure as host-wide or provider limits.

## Decision and next gate

Do not change admission, Store or lease rules, do not drop any fuel
or shape check, and do not add a cache based on a combined stopwatch.
Separate Engine setup from the Module's combined Wasmi validation and
eager translation with the same reviewed workload if investigating
further. Only after identifying a real bottleneck and preserving the
same result, state isolation and budgets should a separately reviewed
candidate be considered. Nothing here establishes behavior on
Windows, macOS, Altare or another filesystem, OS scheduler or CPU.

## Reproduce

The fully bounded [probe](../research/wasm-phases/probe.patch) is
**unapplied**. Build stock from the exact parent with Rust 1.100.1,
locked dependencies and no default features. Generate this reviewed
WAT with Python 3 using the same directory as its template, then
assemble it with the repository's stock example. The probe artifact
is a separate release libtest from a disposable copy with the patch
applied, not the normal executable. Use the compiler-reported
test executable path.

```sh
# Inside the exact parent checkout, before applying the probe:
cargo +1.100.1 build --release --locked --no-default-features --bin toyboxes --example assemble
python3 /path/to/study/research/wasm-phases/station-report.py --out /new/station-report.wat
target/release/examples/assemble /new/station-report.wat /new/station-report.wasm

# Inside a separate disposable copy of the same exact parent:
git apply /path/to/study/research/wasm-phases/probe.patch
cargo +1.100.1 test --release --locked --no-default-features --lib --no-run

# From the proof checkout; use the exact local artifacts and their hashes:
python3 scripts/bench-wasm-phases.py \
  --test-binary /path/to/release/libtest --test-binary-sha256 LIBTEST_SHA256 \
  --station /new/station-report.wasm \
  --binary /path/to/stock/toyboxes --binary-sha256 STOCK_SHA256 \
  --rounds 21 --output /new/phases.json
```

The driver verifies fixture hashes, bounds each process with the
existing wait4 launcher, validates reports/state gates and records raw
observations; the optional stock pair of arguments only enables the
separate CLI control. This study's exact local identities:

| Artifact | SHA-256 |
| --- | --- |
| Station module | `973e1ce37026ae372f97b85d60b995560db685a86189279e0fe102ffab39b5ab` |
| Receipt module | `23fdc1bc97843caf42b86b9cd3ee9c26afbfc4168d99ff86a4acaa5d22a1b042` |
| Release libtest (3,606,096 bytes) | `a2b26d0648e45a84e75e5432ad654032756306c8b31ec9783cc5d216d7d3be47` |
| Uninstrumented Slim (1,949,384 bytes) | `3a66f9a46e4c94d0ffb39d9d701ea8f133ac8641b27e8e1b4a0d3e093e4c3a34` |
| Raw paired receipt | `c66267dfb3a7ef3d7a24d921cfff952a713612267dd936bbf229704a2c74484f` |
