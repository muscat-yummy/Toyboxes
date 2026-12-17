# Same-run GNU and static musl Linux Slim archives: fixed comparison

Freeze before opening any timed guest. No builds, flags, guest, grants,
engine or default changes. This is one comparison of two exact existing
Linux x86-64 Slim packages, not an isolated libc experiment. The older
comparison in docs/static-measurements.md used distinct source checkpoints.
Dynamic loading, Rust targets/target libraries, CRTs, linker and the jobs'
build environments can all differ. Both binaries will run on the same
nonroot x86-64 Linux kernel and userspace. The comparison does not test
a provider, a second kernel or the availability of glibc elsewhere.

## Provenance gate (before any locally executed sample)
Both packages from public exact head 9ccf4a2c2d19941fb60e67e926baffef5f2c81a8,
tree 2a9877b1c4317cb861da0304b3147f6ea34c983f, push workflow 49983045533.
GNU job 154071747187, artifact 17083109140, 8,079,097-byte wrapper SHA-256
2ae139f202e3cad63be64edd48a3038e4159b7deb28e62b1dcd49618c01776c6,
canonical GNU Slim inner ZIP SHA
dc7cea8667e4a0e55a6bafe8138e4ce3f3fc6c451e0b75ce69664fee3daba86d.
Musl job 154071746751, artifact 17083964028, 4,006,249-byte wrapper
SHA 7186444995d458bf2fd5325d3508d41a7ae07074d742f8945b6c545a8b99064e,
canonical musl Slim inner ZIP SHA
80129282f4a311caddba34007481a64821481d039c57a97bb35e6ac2c6b05777.
Require actual wrapper, intact inner ZIP+sidecar and selected ELF bytes,
bounded regular members, exact BUILD/target/compiler metadata, Slim
profiles (no bundled interpreter), no source/metadata mismatch. Record
target-specific flags and requirements; verify expected GNU interpreter
and actual dependencies vs standalone static musl. Record exact stored
ZIP size independently of ELF size. CI smoke is not the measured study;
unobtainable bytes or failed provenance stops here, not a surrogate ZIP,
another source or a new build.

## Exact stock work and untimed gate
Primary: use the same finite four-job 128×128 fixed-point heat diffusion
fixture from research/native-o3 prior evidence at ad459b64, not its
build or timed results, exactly 32 Jacobi passes and 508,032 updates
per job. Exact shared Wasm SHA db4d93522512d3a697bf11b52d61bf94d22368c2c7340ab34123f44efc88b144
and seed oracle SHA 00388ef06d91443f2ab23779ae4ea266476137f7599de2028f1523fa88dad0b5.
Jobs 17,29,43,61 reported and validated by distinct name, exact independent
sum/weight output and 20,552,179 fuel each. Each keeps 8MiB/0B/1core,
default 100M lifetime fuel, filesystem none/network deny; unchanged
pool 32MiB/0B/4core. The jobs are interleaved inside one foreground
process, not one thread per job. Generate an owned cold pool by ordinary
init/create, verify it inactive, make regular-file copies with independent
locks, identical absolute entry paths to immutable staged bytes. Check
raw persisted reports and exact logs, unchanged settings/limits,
zero active reservations and available owned lease locks after completion,
before any operation that could recover state. Clone/setup and checks are
off-clock, no own provider-shaped workload or concurrent processes.
Short startup control: exact included hello manifest (8MiB/32KiB/125m/
100000, uninitialized private home) and identical only 107-byte Wasm
a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5,
greeting with LF/70 fuel and no pool writes. Require one actual untimed
pass of each named case per exact copied executable verified by independent
QA with these invariants before timing; existing hosted package
smokes do not run the diffusion input. Any discrepancy stops study
without normalizing away behavior or substituting jobs.

## Timing and operator decision
One quiet fixed 31 adjacent GNU/static pairs per case, mirrored AB/BA
order and rotate which case goes first, fresh process/copies each time,
on x86-64 nonroot Linux, trusted tmpfs, warmed filesystem reads, empty
PATH, no embedded/detached Python. External hard 128MiB AS per child
via exact pinned native wait4 helper
68cc981969b6f733b52f22981d9227718f9ecfe1beea0f4aaa8dd33ca7d0e03e.
Wall time monotonic full foreground launch/output/wait, whole-child
wait4 user+system CPU and process peak RSS, not isolated engine or
pure startup CPU. Report p50/p95 nearest-rank arm values and median
paired effects and count for both cases, with unknown zero counters
bounded conservatively, not repaired. Journal bounded path-free setup
identities, before-launch row and capped result code, hashes/lengths,
state/fuel and OS metric classification before any assertion can
discard them. Output/deadline bounded; stop own child on limit. No
sample exclusion, redrawing, or alternate variant, and no other run.

Primary positive recommendation criterion (musl for memory headroom,
among these exact compatible choices only): lower bound of median
paired diffusion peak RSS saving >=256KiB AND >=8%, at least 23/31
known individually lower. Median paired reduction is relative to each
GNU sample before taking the median. In addition musl diffusion p95
CPU may not regress by both >5ms AND >10%, p95 wall may not regress by
both >8ms AND >10%, and short hello p95 wall must not regress by both
>1ms AND >25%. At 31 samples p95 is rank 30. Record startup/RSS/CPU
controls and relative bytes without recharacterizing another winner
post hoc. Missing observations use pessimistic rank bounds; unprovable
criterion is not a pass. If no clear win, give compatibility guidance
(GNU depends on its loader and libraries, static does not) and the actual
tradeoffs only. No hard RSS/provider/cross-host guarantee, no inference
about PocketPy or adoption/release.
