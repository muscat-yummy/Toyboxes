# Managed completion: reduce repeated catalog work

This checkpoint compares the `week/batch-engine` runtime with a managed
completion candidate from the same code. It does not change the guest
interpreter, host capabilities, pool limits, admission policy, manifest,
file format, SDK signatures, fuel accounting or stop probing cadence.

## Why this path

An exact control with eight short Wasm greeting jobs used a 2,252-byte
catalog containing only those eight records. Adding 56 inactive but
valid registrations (roughly 693 KiB of local catalog), not additional
running work, raised local median child CPU from 1.954 to 12.213 ms and
wall time from 3.102 to 14.054 ms over twelve alternating samples on one
Linux temporary filesystem. Output and fuel remained identical. Registration
setup was outside the timed command.

A separate temporary phase-instrumented executable on the same source
confirmed eight finalization transactions and 17 file-sync calls
(admission + eight latest-log writes + eight catalog commits) for the
healthy eight-job path. In the finite eight-counter run, 1,160 stop probes
totaled 2.020 ms in the instrumented wall phases versus 297.353 ms in
guest turns; eight Python jobs had 1,000 probes totaling 2.235 ms versus
59.305 ms in guest turns. The embedded guest compilation, once per batch
already, accounted for roughly 14 ms of the observed 16 ms prepare phase.
Nested phase timings are not additive and instrumentation is not a
comparison build or a syscall trace. The host does not permit syscall
tracing. The candidate leaves stop probing unchanged.

## Candidate and fail-closed contract

The shared scheduler still visits the same eligible jobs and supplies the
same grants. SDK completion is immediate per report. The managed CLI
collects reports already completed in the current queue pass and settles
the nonempty group before any deliberate scheduler sleep or next pass.
There is no coalescing timer and no wait for long-running peers to finish,
but visibility can be delayed by remaining visits and I/O in this pass.
This is not a hard cancellation deadline.

Stores are dropped before settlement. Each log is written on its own
existing path. A row-specific error leaves that row active while
other successful rows are still committed. After a successful catalog
commit, release only the matching successful execution locks
before unlocking the catalog; this avoids a visible terminal/free
mismatch during another start. If the catalog write itself fails, no
report from that transaction is committed and no execution locks are
released by it. The foreground owner returns the error and any leftover
durable active reservations remain subject to normal interrupted-owner
recovery. No multi-file atomicity, power-loss guarantee or host
throughput claim is introduced. A failed settlement can also leave an active
row without its old stop marker; the marker is not a durable stop receipt.

The pre-scheduler failure path is all-or-nothing: when any job cannot
be prepared, no guest executes. If the failed rows commit, they show
zero fuel and no output, and the associated locks are released before
the catalog is unlocked. If that commit fails, it does not release
those locks; after the foreground owner exits, a later operation uses
the ordinary interrupted-owner recovery path. This does not change
which preparation or settlement error the caller receives, or make the
catalog and sidecar files one atomic transaction.

Inspect known finite output, fuel/lease equality and independent stop
and owner-exit tests before interpreting benchmarks. Compare exact
unchanged fixtures and binary hashes. A dense-catalog CPU win must exceed
30% median to justify this change; check that the small-catalog path
does not show a sustained >10% median or p95 wall regression, and that
selective stop p95 increases by no more than 15 ms under the observed
polling protocol. Cross-platform CI and real provider tests are
separate evidence, not implied by Linux timings.

## Local result

[Reproduce the exact paired run](bench-managed-completion.md) with the
matching release binaries and a separate fresh home per sample. All 168
timed starts retained exact named outputs and fuel, expected logs, dormant
records, and idle reservations. In the dense 64-record case, median
`start` elapsed time fell **16.359 → 7.079 ms** and median child CPU fell
**15.223 → 5.823 ms**. Small-catalog medians also fell; eight-job
small-catalog p95 rose **5.307 → 5.758 ms** (+8.5%). These are local
alternating samples; in particular a freshly launched process does not
mean a cold filesystem cache.

Independent tests validate per-row log failure versus failed whole catalog
commit, pre-first-grant cancellation, load failure before any execution,
scheduler report ordering and existing local owner interruption.
An independent mixed run on both builds also observed the greeting and
two Python reports complete while a slower counter stayed registered,
running and solely charged against the pool. The two Python jobs
retained their own environment and virtual files; the host did not receive
their virtual output files. The slow peer retained its existing fuel
and result and released the remaining capacity at completion.

The baseline remains separately identifiable. Do not infer real
provider behavior or whole-host limits from these Linux process
measurements.

In a separate 21-pair selective-stop check using
[the two controlled hosting fixtures](hosting.md), both jobs were
admitted, then given the same 25 ms warm-up. The observer issued one
stop and polled `list` at a 5 ms nominal interval to verify the target
stopped, its peer stayed active and `stats` showed exactly one lease
returned. Both targets charged nonzero fuel before they were stopped;
cancellation fuel was not matched between builds. Observed p50 / p95 /
maximum from launching the request to verifying release was
**16.66 / 26.92 / 40.04 ms → 12.47 / 17.96 / 25.48 ms**. The paired
difference p95 was +5.64 ms. This meets the local guard, but does not
prove faster stop processing: one-at-a-time stops do not show a grouping
benefit and this includes external launches and polling. Then stopping
the peer returned every reservation. The 128 MiB process cap described
for the completion benchmark was not the stop-timing setup.

Recommendation: keep this candidate for hosted CI and integration
review. No change to a published release or to the repository's main
branch follows from these local measurements.

## Native package check for explicit retry

The existing Rust tests cover the commit/lease ordering inside the
managed API, including holds during injected commit I/O failure. The
portable archive job adds an end-to-end check of the extracted CLI on
GNU Linux x86-64, Windows x86-64 and macOS arm64. It runs only known
bundled greeting bytes in a fresh private pool. Each release variant
registers two input copies with nonzero memory, CPU and storage
reservations but no guest file capability. It moves the second copy
aside and checks that a normal failed batch returns `E_IO` without a
guest report. Both rows must be failed with zero fuel and empty
logs; no reservation may remain. It restores the same file bytes and
issues one explicit `start` against the same catalog without sleeping,
resetting the pool or making further attempts. Both returns must match the original greeting and 70
fuel, and all reserved resources must again be zero.

Existing unit tests drive the exact commit-vs-lock ordering; the
archive check verifies the operator-visible result across native CLI
processes, not that the earlier brief ordering window can be observed
on demand. It covers the runner's local filesystem, not a physical
device, network storage, power-loss durability or a provider.
There is no automatic retry. Restore only a known trusted artifact
before explicitly trying again.

For a trusted matching archive and its sidecar:

```sh
python3 scripts/smoke-package.py /path/to/ToyBoxes.zip \
  --python-runtime none --exercise-load-retry
```

Use `--python-runtime embedded` for a default archive. The local smoke
is opt-in and the existing static/Alpine acceptance is unchanged. The
package job records `preparation_retry_checked: true` only after the
end-to-end retry and cleanup checks succeed.


The new check passed locally on Linux against the default and Slim GNU
ZIPs from the exact [parent build artifact](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49726211761/artifacts/16967030191),
source `3b908fc98ea89892757e260042bae592150069f5`. The verified inner
ZIPs are `01a917b2af3c185e6a94311b4c53e444601f502a54af112b67dbd3a34d13716c`
(default) and `f126b9513f82f3cc0957b0b744925e0958898fdb873d7ec3321a571aaee5aa43`
(Slim). Each process ran unprivileged with empty PATH and a 128 MiB
Linux address-space limit. This local execution is distinct from the
macOS and Windows package jobs and gives no result for those jobs.
