# Engine development checkpoints: December 16–23, 2026 JST

Goal: reduce a measured cost for a constrained host without weakening
the [existing security contract](../SECURITY.md). Tune the current
interpreter first; evaluate an alternative in a separate prototype only
when it might meet the same behavior with a meaningful improvement.
This is an engineering plan, not a release promise.

| Checkpoint (JST) | Work | Evidence needed to continue |
| --- | --- | --- |
| Dec 16, kickoff | Pin the alpha and current portable source/binary checksums. Define common offline fixtures, admission invariants and the first candidate. Start the edited [engineering log](../agents.log). | Baseline identities, known environment, ownership of tests and measurements; no claims for code only planned. |
| Dec 17 | Measure clean-process Wasm greeting/control, bounded Python CSV and JSON reports at 1, 2, 4 and 8 boxes. Compare repeated-module versus distinct/source-override cases. Measure eager translation separately from guest and scheduler time. | Same inputs and features; report wall median/p95, child CPU, peak RSS, exact fuel/outputs, binary bytes, per-process 128 MiB testing scope. |
| Dec 18 | If measurements show useful repeat cost, prototype batch-local preparation of the exact embedded PocketPy module. | Separate branch. Per-job validation, Store limits/fuel/state and lease return unchanged. Explicit overrides, plain Wasm and connected jobs excluded. Refuse on the same errors as the baseline. |
| Dec 19 | Independent equivalence and pressure tests; review immutable-code lifetimes and prepared-object retention. | Alternating baseline/candidate samples with outputs, fuel, traps, logical limits, stop and cleanup checks. Record failures and regression thresholds. |
| Dec 20 | Compare no-JIT candidates against the requirements, not on speed alone. | Candidate must demonstrate finite fuel, resumable execution, bounded/prepaid host calls, initial/growth admission and readable permissive licenses. Do not enable it in ordinary builds. Record no-go checks when unsupported. |
| Dec 21 | Measure the strongest defensible candidate on the common fixtures, or tighten the current interpreter if no alternative qualifies. | Exact code/binary identity, fixture parity, hard-gate tests and actual measured distribution. No unsandboxed switch or default permission expansion. |
| Dec 22 | Run affected native platform CI and a restricted local smoke; recheck docs/notices. | Windows/macOS/Linux results are marked separately; concurrent limits and cancellation survive. Alpine and per-process limits remain distinct from provider acceptance. |
| Dec 23 | Record adopt, iterate or reject recommendation. | Reproducible before/after table, retention and security review, exact commit and known gaps. Stable release and default merge remain separate decisions. |

## First implementation gate

An embedded-only preparation object may share immutable engine/module
code while constructing one already-admitted batch. No global or disk
cache. Every guest still has its own validation and memory/CPU/storage
reservation, source, linker, store, VFS, environment and logs. Do not
share continuations, interpreter heaps, sockets, or mutable state.
Release extra preparation handles before scheduling. If an override is
set, treat it as a separate input even if its bytes match the embedded
guest. Do not infer provenance from a path or name.

Require zero mismatches in output, fuel, error/cancellation and lease
outcomes. Keep full reservations; physical RSS is an experimental
measurement. Compare like-for-like portable-release builds with the
same embedded guest and CPU settings. Historical binaries can provide
context but are not controls for a code-only change. The initial
adoption bar is peak RSS reduction of at least 1 MiB or 10% relative to baseline, whichever
is greater, at 4 and 8 equal Python jobs; don't accept a sustained
one-job median or p95 wall regression greater than 10%. Treat noisy
observations as inconclusive rather than claims.

Each checkpoint records exact source and artifact identities, commands,
results, unverified conditions and the next reversible decision.
Do not substitute real Altare services, live bot credentials or genuine
remote clients for local workloads. No new permissions or fallback
are implied by this plan.
