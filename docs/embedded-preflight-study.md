# Preregistered study: repeated embedded Python shape checks

No runtime change is selected. This measurement branch starts from the
production-oriented offline-report parent, not a DLR or TinyWasm workspace.

## Hypothesis

ToyBoxes already compiles the exact embedded PocketPy module once within a
single admitted batch. Per-job input validation still repeats the full
module-shape scan for precisely those same bytes. In a process with many
short embedded Python jobs, repeating that scan may consume enough CPU to
justify separating immutable shape facts from each job's memory and source
checks. This is not a proposal to share a Store, count less logical memory,
share across processes or cache files named by the operator.

## Measure before changing behavior

Use the unchanged embedded guest `f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c`
and the same finite Python report in fresh one-owner batches of 1, 4 and 8.
Keep per-job logical limits, CPU weight, storage and fuel identical, verify
the same named reports and reservation release, and keep one external
address-space cap and Linux host.
In a measurement-only build, separately count and time shape scans,
preparation as a whole, and execution; measure exact repeats for controls,
not a paraphrase of earlier speed figures. Record measurement overhead and
the observed variation. Warm serial phase totals are not automatically
equivalent to a cold process CPU or peak RSS measurement.

Go forward only if the estimate for removable shape work after the first
scan at 8 jobs is at least **1 ms and 10% of total preparation**, using
median observations with controls. The 4-job result must point in the same
direction. Compare alternating fresh release-mode test processes to
distinguish the result from jitter before proposing any production edit. If a direct
probe is below the threshold even before implementation overhead, stop and
report that result; leave the product unchanged.

## Boundaries if the estimate passes

Reuse only immutable, profile-specific data about the compile-time module
in one batch, after successful ordinary shape/ABI verification. Check each
job's full Spec, input/source size and its own memory capacity against the
actual declared initial memory; keep per-instance memory and table
limiters, admission order, error classification and resource reclamation.
An even byte-identical filesystem override remains the ordinary
independent path. Store, linker, environment, source, files, fuel, logs,
continuation and stop handling remain per job. Keep Wasmi's own full
validation and eager translation. Do not add a persistent cache or accept
other module paths.

Independent QA must include mixed logical and fuel limits in both job
orders, exact normal outcomes/fuel, one input failure aborting the whole
batch, cancellation/restart and return of all leases. A safe performance
patch must clear the actual end-to-end timing/noise check too. Do not
publish a candidate only because the isolated scan could be made faster.

## Reproduce the measurement without changing the normal checkout

The source snapshot ships an unapplied, test-only patch. It does not change
the normal source or product build. From the root of a trusted evidence
checkout on unprivileged Linux x86-64, use a fresh disposable worktree:

```sh
work=$(mktemp -d /tmp/toyboxes-preflight.XXXXXXXX)
git worktree add --detach "$work/checkout" HEAD
cd "$work/checkout"
git apply --check research/embedded-preflight/probe.patch
git apply research/embedded-preflight/probe.patch
export CARGO_TARGET_DIR="$work/target"
cargo +1.100.1 test --offline --locked --lib --release --no-run
test_binary=$(find "$work/target/release" -type f -name 'toyboxes-*' -perm -100 -print -quit)
cc -std=c11 -Os scripts/bench-rss.c -o "$work/bench-rss"
hash() { sha256sum "$1" | awk '{print $1}'; }
python3 scripts/bench-embedded-preflight.py \
  --test-binary "$test_binary" --test-sha256 "$(hash "$test_binary")" \
  --rss-helper "$work/bench-rss" --rss-helper-sha256 "$(hash "$work/bench-rss")" \
  --pairs 21 --output "$work/result.json"
```

Use the exact lib-test executable printed by Cargo if the find command
does not select it. The offline command needs cached locked dependencies.
The driver verifies the exact source and embedded guest bytes, then uses
one fresh child per case. Its empty PATH and 128 MiB Linux address-space
cap apply to test children, not the host as a whole. Output includes raw
samples and one aggregate per group.

The test command itself checks each exact report and returns all leases.
Probe-off follows the same original code through preflight; it merely
does not record the inner intervals. The outer timers measure the actual
preparation and managed scheduling/settlement in both modes. The
cutoff calculation uses inner elapsed wall intervals and their
same-child preparation duration, not CPU time. Process CPU from the
wait4 helper includes every phase. Calibration records eight empty spans
and a wrapper-loop difference; the threshold is applied to the raw,
conservative estimate, not to a guessed correction.

The separate ignored `embedded_preflight_failure_control` test uses a
missing fourth input to verify that an admitted batch reports no guest
execution or logs and releases every reservation when preparation fails.
It is not included in the timings.

## Result and decision

In the release-mode test, a same-source finite Python job logged
`Above 30 : [33, 37]` and used 15,615,749 fuel. All named reports, committed
states, logs and final zero reservations matched. An independent reviewer
checked the eight-job probe-on/off paths and the separate late missing-input
control. With the latter, the real batch performed three checks, failed on
the fourth source with `E_IO`, scheduled no job and returned every lease.

Linux x86-64, Rust 1.100.1, 21 adjacent alternating pairs per size, 126
fresh test processes. These are elapsed wall durations, not per-phase CPU.
The repeated portion is the sum of measured scans after the first inside
each probe-on process. The fraction is divided by that process's whole
preparation time, then summarized across processes.

| Jobs | Probe-off prepare median (ms) | Probe-on prepare median (ms) | Repeated scans median (ms) | Repeated scans p95 (ms) | Median share of prep |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 23.285 | 24.946 | 0.000 | 0.000 | 0.00% |
| 4 | 25.745 | 24.515 | 0.315 | 0.696 | 1.28% |
| 8 | 25.453 | 28.175 | 0.697 | 0.975 | 2.45% |

Individual eight-job observations ranged from 0.576 to 1.341 ms, and
1.51% to 4.41% of preparation. The empty-span median was about 20 ns.
Probe-on/off preparation differences varied in sign across cases; they
are not estimates of what a cache would save. Even the raw repeated-scan
numbers include work a safe change would retain, such as each job's
memory policy check.

**No change.** At eight jobs the median estimate missed both the 1 ms and
10% thresholds. Keep shape checks per job. No new code path, cache, trust
boundary or runtime default follows from this measurement. This branch
supplies an optional measurement patch, not a product optimization.

Verified binary and evidence SHA-256:

| Input or result | SHA-256 |
| --- | --- |
| 3,973,280-byte release test executable | `46a04a38f952642fc916e2e7bb89ba915e55b5c8d840729634932631bfba0eb6` |
| Unapplied test probe patch | `1c566a424e61555214f677ed7f0fb44874466e30d13d49a245232014f8635571` |
| Conformance proof | `5bcd9b783c04594d7a6bb602b0df9ad7df78038e099b45b3bef5166534b9921e` |
| Raw paired observations | `4cdde279d5e446d26d4030393260b29fc014fe421d364e26b9376a5b75f90fb2` |
