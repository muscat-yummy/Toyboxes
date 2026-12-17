# GNU Slim: opt-level 3 reduces CPU on a sustained Wasm batch

A native GNU x86-64 Slim build with Rust `opt-level=3` used **15.47%
less whole-process CPU** by paired median on the four-job diffusion batch:
7.795 ms less, 28/31 CPU wins. Foreground wall time did not materially
change. The executable and archive each grew 247,896 bytes, and observed
batch peak RSS rose 268 KiB by paired median.

All preregistered gates passed. This supports reviewing an **optional**
GNU Slim profile for similar CPU-sensitive work. Keep the default `s`
profile; this comparison is not a general promise of faster completion,
lower memory, or improvement for other targets, features or guests.

## Exact comparison

| Measurement | Existing s | Candidate 3 | Within-pair result |
|---|---:|---:|---|
| Diffusion CPU p50 | 52.656 ms | 45.664 ms | 7.795 ms saved (15.47%) |
| Diffusion wall p50 | 93.655 ms | 93.711 ms | 0.917 ms saved (0.97%) |
| Diffusion wall p95 | 106.110 ms | 105.496 ms | arm percentiles, not paired |
| Diffusion peak RSS p50 / p95 | 2,952 / 3,004 KiB | 3,212 / 3,340 KiB | paired median +268 KiB |
| Tiny hello wall p50 | 3.529 ms | 3.971 ms | +0.320 ms (9.63%) |
| Tiny hello wall p95 | 8.658 ms | 8.471 ms | arm percentiles |
| Stripped ELF | 1,960,840 B | 2,208,736 B | +12.64% |
| Canonical ZIP | 3,844,026 B | 4,091,922 B | +6.45% |

The paired statistics use per-pair differences and ratios, not differences
or ratios of marginal medians. Tiny hello is not faster; both startup
guard dimensions did not exceed their thresholds. Its paired CPU regression
is conservatively 14…63 µs (+0.25…2.76%); one candidate hello reading is
unknown and retained. Its paired peak RSS is +260 KiB (p95 2,480→2,824).
See [the full summary](summary.json) for observed distributions.

## What stayed fixed

Exact integrated source
`d1953afbdf2e386953c74518c0b1833d3ce119a5`, tree
`6594f341ca61b7750d1f4fe7a2f1b4055a2afa51`; official Rust 1.100.1, locked
offline native release/no-default with independent fresh targets.
Only the candidate sets `CARGO_PROFILE_RELEASE_OPT_LEVEL=3`. Target, features,
Rust deps, linker, symbol stripping, ThinLTO, one codegen unit and default
panic behavior match; stock ELF and ZIP reproduce exact sealed hashes.
ABI inspection found the same loader, libc and libgcc requirements, no
RPATH/RUNPATH and max GLIBC_2.34. The two canonical ZIPs have the same 82
members, modes and content except binary and its checksum metadata.
See [codegen and binary identities](build.json).

Each real batch contains four names with four independent seeds, exactly
32 sweeps over a fixed 128×128 Jacobi grid per job (508,032 interior updates),
and one sum/checksum report. No padding loops, filesystem access, network,
guest features, input changes or extra fuel. Each guest reserves 8 MiB /
0 B / 1 core with the same default 100 million lifetime budget; the fixed
pool is 32 MiB / 0 B / 4 cores in both arms. All returned checksums and
20,552,179 used fuel per guest matched, and the exact terminal rows, logs
and lease refunds were verified by name (not completion order). There are
no host/provider or OS scheduling policy changes.

## Evidence and reproduction

- [Pre-data rule](prereg.md), [paired driver](bench.py),
  [full attempt journal](attempts.jsonl) and [summary](summary.json).
- [Diffusion](diffusion.wat) and [independent fixture generator/oracle](diffusion-oracle.py).
  The exact evaluated 846-byte Wasm is SHA-256
  `db4d93522512d3a697bf11b52d61bf94d22368c2c7340ab34123f44efc88b144`.
  [Independent batch QA](diffusion-proof.json) ran each arm once before
  timing. [Known QA](known-proof.json) used the actual extracted archives
  for stateless hello, exact explicitly detached f203 PocketPy report and
  ordinary managed named missing-input recovery with one explicit retry.
  No concurrent-report order guarantee or embedded Python performance claim.
- 31 adjacent AB/BA pairs per case, 124 completed launches and 310 exact
  reports; no timing retry or sample removal. Linux x86-64 GNU non-root,
  empty PATH and warm filesystem cache, external 128 MiB address-space
  cap per child only, not an RSS ceiling. CPU/RSS are wait4 whole-child
  observations, wall includes the foreground child and output capture; no
  isolated interpreter/scheduler cause shown. Setup and state verification
  were off-clock. Seed path hashes in [seed-seal.json](seed-seal.json)
  change when regenerating the same inputs at a new owned path.
- Build both in clean independent existing-profile target directories with
  `cargo build --locked --offline --release --no-default-features --target
  x86_64-unknown-linux-gnu --bin toyboxes`. Leave the profile override
  unset for stock, set it solely to 3 for candidate and use the existing
  `scripts/package.py` slim recipe. The sealed local artifacts are not
  committed or released. Generate the fixtures from the reviewed assembler
  and oracle; `bench.py seed --help` and `compare --help` describe the
  owned local lab. A scheduler/configuration tradeoff is separate
  evidence; do not mix these figures with a different CPU reservation.
