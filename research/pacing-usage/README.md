# Lower report latency by spending available pool capacity

On the same GNU x86-64 Linux Slim ToyBoxes build, the shipped private
PocketPy report finished in a median **94.8 ms instead of 291.9 ms** when
its request was raised from 0.25 to 1 core. The median saving within the
21 pairs was **195.4 ms (67.8%)**; every pair was faster. This is an existing
configuration choice, not an engine change or CPU saving.

## When this helps

Use a larger request only for a latency-sensitive job with tracked capacity
already free. In this example a single job at 1 core reserves all of the
existing 1-core pool's CPU, 750 millicores more than before. A second guest
could use that spare capacity with the lower setting, but not with the higher
one while it is held. Don't raise the pool limit, CPU cap or lifetime fuel to
apply this advice. Choose the lower setting when other jobs need that share.

For a **new registration** in a trusted local pool, place the following
at the top level of the manifest (before an `[env]` table, if present):

```toml
cpu = "1core"
```

Check the effective manifest with
`toyboxes check-config FILE.toybox --details --json`, and use
`toyboxes stats --json` to see the configured pool and active reservations.
`create` snapshots settings: changing a file alone does not alter a
registered job. A new registration or deliberately re-registering an inactive
job is required to change it; don't remove original state just to test.
Ordinary `start NAME` retains existing admission checks and may reject if
capacity is insufficient. Nobody needs a new command, runtime or permissions.

The [existing scheduler contract](../../docs/engine.md#fuel-and-scheduling)
uses 500 fuel units per configured millicore each turn; a yielded job waits
for at least 2 ms from turn start, or longer according to elapsed turn time
and its CPU request. More reserved CPU affects both mechanisms. The short
hello control already finished in one turn at either setting and showed no
latency improvement. This is not OS priority, a hard CPU or RSS limit, a
guarantee of latency, or evidence from a real hosting provider.

## Exact observations

Both arms ran the same sealed stock executable, fixed 64 MiB / 64 KiB /
1000m pool, one fresh owned clone per child, and the same input, lifetime
budget and permissions apart from CPU request. The report had 32 MiB /
32 KiB reservations, private in-memory files and network denied; the exact
stock f203 PocketPy was explicitly supplied. It returned
`Above 34 : [37]` at 15,560,953 fuel every time; no host report file was
written. Hello had 8 MiB / 32 KiB reservations and no file capability and
returned its original greeting at 70 fuel. Exact CLI JSON and durable rows,
logs, idle quota state and free locks all matched. The tests do not extend
this result to concurrent starts, another runtime or a different machine.

- **Separate test-only attribution:** 5 pairs, report turns 125→32 and
  yields 124→31 in every pair. Paired median measured thread sleep declined
  199.6 ms (78.2%), 5/5 met both thresholds. These samples record actual
  sleep around the unchanged call, not a decomposition of production latency
  and not isolated effects of grant size versus divisor. Hello's independently
  checked one turn, zero yields/sleeps is separate.
- **Uninstrumented stock CLI:** 21 adjacent pairs per case, complete 84 child
  starts, no missing counters. Report p95 wall 321.588→120.317 ms. Its
  paired CPU median **increased by 1.012 ms (3.59%)**, within the fixed
  no-regression guard, and paired peak RSS was unchanged. No CPU-speed claim.
  The short control passed: paired median wall +0.337 ms (+8.64%) and CPU
  +0.384 ms (+15.59%), below the corresponding absolute guard thresholds.
- Native Linux x86-64 GNU Slim/non-root, empty PATH/private trusted tmpfs,
  external 128 MiB address-space cap for each child, warm filesystem cache.
  Wall is the foreground start process, not the setup or later checks;
  CPU/RSS are whole-child wait4 observations. Paired percentages are medians
  of per-pair ratios, not ratios of marginal medians.

One executor connection was lost before setup/attempt journal creation;
no measured child could have launched. The byte-identical seed was recreated
at the same owned path, original pinned hashes matched, and the first actual
series completed. Neither measured series was replayed, filtered or
substituted. The probe code is archived *unapplied*, not a runtime edit.

## Reproduce the owned experiment

Read [preregistered rules](prereg.md), [probe build](probe-build.json),
[independent QA](qa.json), [seed seals](seed-seal.json) and exact
[probe](probe-summary.json)/[CLI](stock-cli-summary.json) summaries. Full
[probe](probe-attempts.jsonl) and [CLI](stock-cli-attempts.jsonl) path-free
journals preserve each attempt/result and settings. The input catalog file
includes absolute path strings; a new trusted scratch directory yields a new
seed hash, which must match across all of that experiment's attempts.

Use exact integrated source d1953afbdf2e386953c74518c0b1833d3ce119a5,
the pinned GNU Slim CLI and repo Linux helper `scripts/bench-rss.c`.
`python3 research/pacing-usage/bench.py seed --help` describes the private
lab setup. For probe reproduction only, in a disposable exact checkout
copy `pacing_probe.rs` into `src/engine/`, apply
`probe-not-applied.patch` with `git apply --unidiff-zero`, and build
the release/no-default libtest as identified in probe-build.json under
Rust 1.100.1. The driver has explicit `probe` and conditional `cli` modes
with exact pinned inputs; no in-place project, source or production state
changes. Don't read the observation as a mandate to retime or alter policy.
