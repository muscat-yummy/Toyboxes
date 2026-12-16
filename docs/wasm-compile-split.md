# Wasm preparation: split Engine and Module work

The [previous phase study](wasm-phase-study.md) measured Config,
Engine creation and Wasmi module creation in one interval. This
follow-up separates them on the same finite workloads. **Do not
prototype reuse based on these results.** Combined Module creation
is a material span here, but the same-byte repeated subset did not
meet the recorded threshold. No runtime or release change.

## Workload and checks

The exact [study parent](https://github.com/muscat-yummy/ToyBoxes/commit/fbede85d82a675abe425256e0bf9e07823ef3519)
and exact fixture bytes were used. There were 21 adjacent alternating
probe-on/off pairs in each of three cases: one receipt, one station
report, and a mixed batch with four of each. Each fresh process ran
two starts on the same catalog after off-clock setup. A repeat
is a second normal in-process start, not prepared-code reuse.
Linux x86-64, Rust 1.100.1, locked release Slim libtest, 128 MiB
address-space limit **per child process**, not a group cap. No new
uninstrumented CLI measurement.

Across 126 processes, 252 starts and 840 reports, outputs and fuel
matched exactly: receipt 327 and station 828,332 per guest. Each
observed terminal record and log matched; reservations were zero and
the independent lease locks were available. Separate independent
prerequisite on/off checks validated the new fields and the old
report/fuel/state contract before timing.

- **Engine/config**: Config defaults and settings plus actual
  `Engine::new`.
- **Module**: actual eager `Module::new` call, including Wasmi
  parsing, validation, translation and its own setup. It excludes
  ToyBoxes preflight, post-compile ABI checks, Store creation,
  error formatting, and recorded scheduler or settlement work.
  It is not a pure translation timer.
- The aggregate is the sum of those two disjoint windows in the same
  sample. Unattributed intervals remain in the outer residual.
  The earlier combined timer had a different bracket; don't
  subtract its medians from this study.
- Raw Module windows use preparation order, not completion order.
  Checked input digests and the fixed receipt/station order identify
  zero-based ordinals 2 through 7 as the repeated-byte visits. These
  are six of eight by count, not by time or by resources saved.

## Repeated mixed eight

These are elapsed times, not CPU. Shares are medians of each sample's
phase divided by its own foreground, not ratios of separate medians.

| Disjoint work (or noted subset) | Calls | Median | p95 | Median share | Trials meeting both floors |
| --- | ---: | ---: | ---: | ---: | ---: |
| Config + Engine | 8 | 0.043 ms | 0.119 ms | 0.171% | 0/21 |
| All Module calls (diagnostic) | 8 | 5.976 ms | 8.733 ms | 23.377% | 19/21 |
| Module exact-byte repeat subset | 6 | 4.477 ms | 6.514 ms | 17.647% | 2/21 |

The [preregistered screen](../research/wasm-compile-split/preregistration.md)
required at least 1 ms and 20% by medians, both floors in at least
15 trials, and at most 5% magnitude of the median paired observed
mode difference. The all-Module line includes first visits and
was not a reuse criterion. The repeat subtotal ranged from 0.204 to
7.359 ms; its median of 17.647% and p95 of 21.976% don't establish
a robust 20% opportunity. On the first mixed start the repeat subset
was 4.489 ms and 17.686%, 4/21. Singleton repeated Module medians
were 0.749 ms for receipt and 0.693 ms for station; neither has
a repeated-byte visit.

The repeated mixed foreground median was 25.482 ms on versus
25.146 ms off. The **median signed per-pair** on-minus-off difference
was +0.205%, within the gate, but ranged from -49.636% to +89.314%
(p95 +88.796%; 12/21 outside ±5%). That describes the observed
mode comparison, not isolated observer overhead; the off build
still checks inactive hooks. This is not a product latency,
capacity, or provider claim.

**No-go.** Do not add an optimization based on this workload.
Even the measured repeat span bounds only an idealized opportunity:
it is not a gain after retaining all checks and paying any lookup
and retention costs. There was no test of all-distinct modules, no
attempt to share an Engine between customers, and no change to
input reads, preflight, compilation, fresh Stores, configuration,
capabilities, quota, fuel or lease rules. If a different real workload
later motivates a candidate, separately preregister it and compare an
all-distinct useful-data control as well as matched exact bytes within
one already-admitted batch. Do not skip validation for new bytes or
share guest runtime state.

## Reproduce

Use the station module from the exact prior recipe. In a **disposable**
copy of this evidence checkpoint, apply the prior probe followed by
the incremental [split patch](../research/wasm-compile-split/split-probe.patch).
Both are unapplied in this tree. Use the test executable path actually
printed by Cargo and its digest; local rebuild paths may differ.

```sh
git apply research/wasm-phases/probe.patch
git apply research/wasm-compile-split/split-probe.patch
cargo +1.100.1 test --offline --locked --release --no-default-features --lib --no-run

python3 scripts/bench-wasm-compile-split.py \
  --test-binary /path/to/release/libtest --test-binary-sha256 LIBTEST_SHA256 \
  --station /new/station-report.wasm --rounds 21 --output /new/split.json
```

| Measured artifact | SHA-256 |
| --- | --- |
| Receipt Wasm, 276 bytes | `23fdc1bc97843caf42b86b9cd3ee9c26afbfc4168d99ff86a4acaa5d22a1b042` |
| Station Wasm, 33,218 bytes | `973e1ce37026ae372f97b85d60b995560db685a86189279e0fe102ffab39b5ab` |
| Split release libtest, 3,627,648 bytes | `e96a421cb175e76096526d2d93be40ebd1df536606ca68860d7bb2b61228da35` |
| Independent prerequisite QA receipt | `539dc23cfc2291d8f73a02546a014c4ffab2075c4ff676021594cf803652201a` |
| Raw paired receipt, 768,862 bytes | `e5c76666ec6b1c589a92c079fddd48158ebbf708ddd1796323c3e69a7af25cf8` |
