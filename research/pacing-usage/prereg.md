# Stock CPU reservation latency: preregistration

No runtime/policy/default changes or comparison between binaries. Exact
consolidated product d1953afbdf2e386953c74518c0b1833d3ce119a5, tree
6594f341ca61b7750d1f4fe7a2f1b4055a2afa51, exact GNU x86-64 Slim sealed
fa904723d8013a45dfed47b0e9ac2ebd078f5b150ba12ee5eba0e770caf0f9d5.
Goal: explain and verify an operator choice for one private short-lived
latency-sensitive report with spare already configured capacity. Keep fixed
64 MiB, 64 KiB, 1000m overall pool both arms. Explicit registration request
250m (unchanged report default) vs 1000m (existing documented per-guest max);
this consumes 750m more of the same pool. Not a faster interpreter,
hard process CPU limit, fair reallocation benefit, or advice to change
resource budgets on an occupied host. No promise of individual CPU time.

Workload: shipped private Python report main.py SHA177b846f... and manifest
SHA6709e1d9..., exact stock f203 PocketPy via explicit absolute override for
both Python arms only. Ordinary 32MiB/32KiB private filesystem, network deny,
LIMIT34, untouched literal default fuel, exact log "Above 34 : [37]\n",
15,560,953 fuel. Make isolated same sibling files and register exact stock
report or its only extra CPU line (before the env table). Tiny shipped hello
control uses same two explicit CPU requests with its original guest bytes,
8MiB/32KiB/non-filesystem/100000 fuel, exact "Hello, ToyBoxes!\n" /70 units.
Create two private idle seed catalogs per case via exact uninstrumented CLI
init/create, distinct matching fixtures. Admission repeats in fresh owned
independently cloned homes with exact entry/limits and pool source immutable.
Check exact reports/logs/fuel/terminal persisted rows/private host files
unchanged and all memory/storage/CPU reservation counters and locks released,
before read-side recovery can hide abandoned work. No concurrent real or
provider workloads. Authorized native nonroot GNU x86-64, 128 MiB external
Linux address-space hard limit per child, trusted tmpfs, empty PATH, local only.
Recovered owner or over-admission not a measured success.

## Stock attribution first, test-only

Fresh exact source native release libtest/no-default-features same Rust1.100.1
or report mismatch. Use test-only scheduler ledger on actual same seed,
unchanged clock/grant calculation and call ordering, record turns, yields,
measured wall span of actual sleep and existing turn span; no extra reads
in engine on production paths (cfg test), no clock subtraction, trace only
this single admitted guest. Emit bounded path-free record after run.
Run independent functional probe once each layout/CPU first (outside gate),
then 5 adjacent report AB/BA pairs. Gate needs report 1000m strictly fewer
turns/yields all 5, median actual sleep savings >=20ms and >=50%, 4/5 both
thresholds; hello both have one finishing turn, zero yields/sleep in separate
sanity. Test-only timing is checkpoint attribution, not causally separating
quantum vs backoff or whole stock process, and timing observer may perturb
values. Stop if incomplete or unproved. Do not alter fairness or sleep caps.

## Known-exact uninstrumented stock CLI, only if attribution passes

21 adjacent AB/BA pairs per case, report + hello, alternate case order, no
new builds/timing concurrently. Same stock sealed ELFs both arms, only one
CPU request differs. Fresh child each, unchanged helper with 128 MiB AS;
warm filesystem cache, monotonic around actual managed start child and
captured output, and whole-child wait4 CPU/RSS. Initial init/create, copying
idle catalogs, state/log/lease verification off-clock. One durable bounded
path-free JSONL attempt+result (status, lengths/hashes, types/errors and
metrics) per child including failures before terminating; bounded capture
prefix, cap+timeout cleanup of own process only. Missing/zero CPU and RSS
are unknown, never discard, replace, or treat as zeros. Conservative
within-pair upper regression/lower savings and order-statistic bounds;
unproved counters mean unproved corresponding gates. Any semantic or
receipt failure stops, not a sample to rerun.

Report pass: median paired elapsed savings >=20ms AND >=25%, 17/21 faster
and high-setting nearest-rank wall p95 not higher than low. No primary
paired median CPU increase both >1ms and >10%, peak RSS paired growth
<=512KiB. Tiny hello must not worsen wall/CPU paired medians both >0.5ms
and >10% or wall p95 both >1ms and >15%; paired RSS growth <=512KiB.
Measure end-to-end totals and bounded output, not provider entitlement.
Primary paired percentage is median pairwise ratio not independently
reported arm medians. Conditions are keep one job at a time with actual
unused tracked capacity; 1core reserves all this example pool's CPU. Never
recommend increase of existing pool or hidden defaults. No promotion,
release, host-provider, unrelated benchmark or product claim.
