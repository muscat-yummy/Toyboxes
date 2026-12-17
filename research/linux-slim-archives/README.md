# Same-source Linux Slim archive comparison

The GNU and static musl x86-64 Slim executables are from separate package
jobs in [one official CI run](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533)
for [exact source 9ccf4a2c](https://github.com/muscat-yummy/ToyBoxes/commit/9ccf4a2c2d19941fb60e67e926baffef5f2c81a8).
Both use Rust 1.100.1, the same source, the locked dependencies and the
release profile without default features. These are CI artifacts, not a
release or a prebuilt optimization. This is a comparison of distributions,
not controlled attribution to libc: target, linker, CRT, loading and
libraries can differ. The [older GNU/musl comparison](../../docs/static-measurements.md)
measured different source checkpoints.

| Exact artifact | ELF bytes | Canonical inner ZIP bytes | Native linkage |
| --- | ---: | ---: | --- |
| [GNU Slim (inside GNU wrapper)](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533/artifacts/17083109140) | 1,956,744 | 3,849,418 | x86-64 GNU loader, libc and libgcc; max observed required version GLIBC_2.34 |
| [Static musl Slim](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533/artifacts/17083964028) | 2,052,352 | 4,000,928 | No ELF interpreter or shared-library dependencies |

The static executable is 95,608 bytes larger (+4.89%); its canonical
ZIP is 151,510 bytes larger (+3.94%). A wrapper download may include
a Default variant as well; its size is not the size of the Slim ZIP.
[Exact provenance](provenance.json) records wrapper/inner/ELF identities,
toolchain, sidecars, and observed linkage. The musl artifact is static
PIE: the presence of dynamic relocation metadata does not imply a loader
or a shared-library dependency. Verified archive checks are not the paired
execution or blanket host compatibility. Workflow artifacts are
time-limited and may require authenticated access.

## Protocol

The [frozen rule](prereg.md) asks whether the static archive materially
reduces **peak RSS** on the reported managed workload without worse
foreground tails. Primary work is four independent 128×128 integer
diffusion jobs, each 32 Jacobi sweeps and 508,032 interior updates.
See the [pinned prior fixture and independent oracle](https://github.com/muscat-yummy/ToyBoxes/tree/ad459b64ba771679a91bd63de89262db9536027b/research/native-o3).
Guest bytes, inputs, fuel and limits are identical; that earlier study
is fixture evidence, not current timing. Each guest keeps 8 MiB/0 B/
1 core and the default 100,000,000 lifetime fuel, with no filesystem
or network capability. The four jobs use one foreground scheduler and
a 32 MiB/0 B/4-core logical pool. A stateless shipped hello with 70 billed
fuel and no pool is the short control. These are Linux Slim Wasm results;
they do not characterize Python.

The [intake script](intake.py) verifies the exact two wrapper ZIPs, sidecars,
BUILD and package metadata, and executable linkage without running the
artifacts. [Functional QA](qa.py) uses a disposable local cold seed created
by the native CLI and compares exact output, billed fuel, durable state
and lease release for each binary before the [paired driver](bench.py).
Use only the pinned inputs listed in the preregistration; the two binaries
are not rebuilt. Init/create, copied catalog setup and result checks are
outside the timed boundaries. A separately capped native launcher supplies
whole-child wait4 user+system CPU and high-water RSS, and the monotonic
wall interval includes process launch, foreground work, pipe capture and
exit. The 128 MiB external address-space ceiling applies per observed
child, not to aggregate reservations, measured RSS or a hosting provider.

## Result: lower RSS, but the batch tail guards failed

The only paired run used one nonroot Linux 6.18.64 x86-64 test host,
with warm file reads and tmpfs trial homes. It finished 31 adjacent pairs
per case, 124/124 launches and 310 exact executed reports. Both Slim binaries returned the same
results and billed 20,552,179 fuel per diffusion job or 70 per hello.
Raw terminal catalog state matched the intended completed rows, logs
matched by registration name, and all reservations and job leases were
released. No attempts were dropped or replayed.

| Workload and metric | GNU p50 / p95 | Static musl p50 / p95 |
| --- | ---: | ---: |
| Four-job diffusion elapsed, ms | 103.334 / 119.544 | 100.923 / 131.926 |
| Four-job diffusion child CPU, ms | 57.751 / 78.700 | 58.535 / 95.213 |
| Four-job diffusion child peak RSS, KiB | 2,900 / 2,984 | 2,372 / 2,436 |
| Hello elapsed, ms | 4.263 / 6.729 | 2.942 / 5.662 |
| Hello child CPU, ms (conservative bounds) | 2.210–2.316 / 5.219–5.540 | 1.026–1.096 / at least 3.139 |
| Hello child peak RSS, KiB | 2,432 / 2,472 | 1,748 / 1,808 |

These are marginal nearest-rank quantiles (p95 rank 30 of 31). The diffusion
paired median RSS saving was **512 KiB (17.75%)** with **31/31** static
runs lower. But diffusion p95 wall increased **12.382 ms (+10.36%)**
and p95 CPU increased **16.513 ms (+20.98%)**; both exceeded their preset
absolute and relative guards. Paired median diffusion wall saving was
only 0.891 ms (17/31); paired median CPU rose 1.395 ms. These medians and
p95s do not establish an intrinsic slowdown or speedup for any individual
interpreter operation. Hello p95 wall passed its guard; paired median
hello wall saving 1.057 ms (26/31) and peak RSS saving 684 KiB (31/31).
This is an observed short-process comparison, not a cold boot measurement.

One GNU and two static hello CPU readings were unavailable (zero
wait4 readings). They remain unknown in the original pairs; all diffusion
metrics and other hello metrics were present. No finite upper bound for
static hello p95 CPU follows from this sample, as two observations were
unknown. Metric bounds, per-pair changes, and the guards are in
[summary.json](summary.json). The [bounded raw journal](attempts.jsonl)
keeps each attempt, status, captured-length/digest, classification,
fuel evidence and whole-child measurement. The separate untimed
[QA result](qa.json) and [QA attempt journal](qa-attempts.jsonl) identify
the 4 prerequisite guest calls, independent of timing.

**Operator choice:** do not switch solely for memory or throughput based
on this experiment. When the GNU loader and libraries are compatible,
both options may be useful but the static result missed the joint
RSS-and-tail screen. The static archive is a compatibility option when
the GNU loader or libraries are unavailable, not proof that it will run
on a particular host. Keep the same workload, cap and permissions when
checking a trusted applicable archive; don't infer provider compatibility,
RSS quotas, signing, or speed for other platforms or Python from this run.
