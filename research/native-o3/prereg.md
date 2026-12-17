# Native GNU Slim Rust opt-level s vs 3: one gated decision

Before either build, candidate, calibration or timings. Exact consolidated
source d1953afbdf2e386953c74518c0b1833d3ce119a5 /
6594f341ca61b7750d1f4fe7a2f1b4055a2afa51. No equivalent previous native
comparison found in source history/checkpoints. Earlier native s→z only
tested size; earlier PocketPy -Os→-O2 rebuilt a different guest C compiler
recipe. This is one host Cargo release parameter, not a guest recompilation,
config/pacing change, default change, JIT/unsafe, fuel/grant/cap change, or
dependency update.

## Provenance and deterministic size gate first

Fresh isolated native x86-64 GNU Slim ELF builds from unchanged tree, pinned
official Rust 1.100.1 commit 20ddd01716a87c0fcf06ae4752d85a4abc15bcdf,
locked offline release/no-default, 2 jobs, nonincremental. s with environment
override unset must reproduce earlier exact ELF fa904723d8013a45dfed47b0e9ac2ebd078f5b150ba12ee5eba0e770caf0f9d5.
Only candidate sets CARGO_PROFILE_RELEASE_OPT_LEVEL=3, retaining symbol strip,
ThinLTO, one codegen unit, panic behavior, features, target, deps, linker.
Audit actual effective compiler commands and fresh identity, ELF loader,
NEEDED, RPATH/RUNPATH and max glibc requirement; no worsening or provenance
drift. Fail if stripped ELF grows >512KiB OR >25%. If ELF passes, exact
canonical stored GNU Slim ZIP from each via unchanged existing packager;
same member/metadata contract/notices/helper, baseline reproduces
9404df3a85f420fdd765c6d215384c890a8e7af7a2f757234afbafcb999bc88f.
Candidate ZIP may not grow >512KiB OR >15%. Reject early on deterministic
gate failure; no substitute compiler setting, timing or archive guess.
These caps bound a practical optional tuned variant.

## Conditional functional and paired runtime gate

Primary use one real four-job managed batch of finite 128×128 fixed-point
sensor-grid diffusion, 32 Jacobi sweeps, true neighbor payload updates and
independent exact weighted checksum and sum; no NOP padding, no VFS/time
waiting workload, no hot exploit or malformed input. Single validated Wasm
fixture (or same template for alternate seed values) with fixed memory and
ordinary declared bounded env if used, one short log, egress denied.
Four explicit distinct seed/job names, per guest 8MiB/0B/1core/default
lifetime100M, fixed pool32MiB/0B/4core (existing limits). Each batch checks
canonical keyed report name/output/fuel, all raw persisted terminal rows
unchanged apart from expected results, same logs, nonstate file bytes and
open/lease release; don't require completion order. Similar one-shot run
is untimed functional; no performance attributed to isolated guest CPU.
One exact stock calibration pins reached fuel and fixture digests before
any pair. Sustained control useful only if no fuel changes/high cap work.
Short-startup control: actual stateless native hello original 8MiB/32KiB/
125m/100000, exact 70 fuel and greeting with absent owned home.
Independent exact candidate vs stock ordinary API lifecycle in disposable
pool (reuse current helper if suitable), named missing input/settled
failure before guest, zero usage, single retry after reintroducing
identical owned input. Probe unchanged detached f203 shipped private Python
report (explicit guest, exact log/15560953, unchanged permissions/fuel),
untimed only. No vulnerability reproduction, live host/provider or release.

Exactly 31 adjacent AB/BA pairs per measured case, alternate case order;
only fixed CLI start/run on clock. Fresh Linux x86-64 nonroot children,
same external hard 128MiB address space, PATH empty, warmed filesystem
cache, same files and state/lease setup, known C wait4 launcher, quiet
slot no overlapping heavy tasks. For every attempted child journal
bounded path-free status/stderr & stdout lengths/hashes and metric
classification before abort (attempt record before launch); cap streams,
deadline, kill only its own group; no replay, excluded data, or score
without exact parity. Wall monotonic end-to-end and whole-child wait4
CPU/RSS (not pure interpreter time). Keep zero/missing as unknown, not
zeros: conservative candidate-upper/baseline-lower intervals over pairwise
medians and arm p95; mark guard unproved if intervals cannot certify.
An ordinary semantic discrepancy fails regardless of performance.

Primary pass requires paired median whole-child CPU saving >=2ms AND >=10%,
and at least 23/31 CPU wins; batch wall nearest-rank p95 not worse by both
>5ms and >8%, paired median wall not worse by both >2ms and >5%. Tiny hello
startup wall paired median not worse by both >0.25ms and >10%, p95 not worse
by both >1ms and >15%; CPU median not worse by both >0.25ms and >10%.
Paired peak RSS no growth >512KiB per case; p95 peak RSS ≤+1024KiB per case.
Use differences/ratios *within pairs* for median; arm p95 as stated. A full
pass only permits recommending an optional reviewed GNU Slim profile,
not cross-platform or embedded-default speed or automatic product rollout.
