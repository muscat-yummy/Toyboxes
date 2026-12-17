# Bounded heating degree-days: MiniWasm and Wasmi reference

This is a new observation on the same verified result-loop workload,
not an engine change or a ToyBoxes product benchmark. The exact parent
is bf889f9e52714dcf7df541a4123867bc8574a21e. Keep the parent's raw focused
test stdout, including its final blank line: it contains the separate
30-pass/1-fail outcome. No test on Wasmi grant-partition equality was
rerun, normalized into a pass, or included in this timing study.

Both pre-existing release examples perform the same useful day-by-day
integer calculation on the same 166-byte module. For the primary each
process does 64 calls of the bounded 3,660-day synthetic temperature
case and returns 174,964 for every call. A separate short process
does one 7-day call and returns 2,447. The model covers ten 365-day
cycles plus ten days; it is not a forecast. The independent formula
and exact result-loop module are in the parent evidence.

The sealed per-call grants are MiniWasm 200,000 and Wasmi reference
250,000 in their own units. The longer case spends 146,429 MiniWasm
steps or 153,745 Wasmi units per call; the short spends 309 or 319.
Neither represents elapsed work or a conversion rate. The shared
runner refuses a child if any of its repeated results or fuel differ.

The [preregistration](prereg.md) fixes one adjacent matched comparison
and a near-reference specialization screen, not an adoption rule.
The repeated case prepares once in each process then creates a **fresh**
Mini VM or Wasmi Store/instance each time. It includes the first call.
It is not reuse of live VM state or a pure dispatch benchmark.

## Result: useful coverage, not near-reference performance

The one exact series completed 31 adjacent pairs per case, all 124
process launches and 4,030 calls matching their expected result and
per-run accounting. Independent [untimed checks](qa.json) first
verified the exact inputs and grants. No measured sample was repeated
or excluded.

| 64 fresh calls, once prepared | MiniWasm p50 / p95 | Wasmi reference p50 / p95 |
|---|---:|---:|
| Whole-child CPU | 244.969 / 432.639 ms | 9.882 / 17.710 ms |
| Runner execute total | 242.225 / 428.253 ms | 6.931 / 13.300 ms |
| Foreground process wall | 247.662 / 436.299 ms | 12.129 / 22.498 ms |
| Whole-child peak RSS | 1,316 / 1,340 KiB | 1,872 / 1,920 KiB |
| Runner preparation once | 58.549 / 1,155.530 μs | 157.123 / 613.679 μs |
| Runner instantiate total | 51.645 / 184.979 μs | 72.614 / 382.016 μs |
| Enclosing runner iterations | 242.298 / 428.355 ms | 7.178 / 13.404 ms |

MiniWasm used **24.10×** the child CPU and **35.44×** the reported
execution time by the median of the within-pair ratios (not ratios
of the arm medians). **0/31** of each came within the 2× screen.
Both p95 ratio guards also failed even though both execution medians
cleared the minimum signal floor. MiniWasm's runner ELF was 669,096 B
versus 1,432,720 B (53.3% smaller), and its paired peak RSS was 560 KiB
lower. The size arm of the footprint guard passed, not enough to
justify more performance work on this engine from this workload.

With one seven-day call, fresh process wall p50 was 5.550 ms vs
5.254 ms; p95 8.501 vs 11.979 ms. Paired median wall ratio was
0.983, illustrating why separate medians and paired effects must
not be conflated. One wait4 CPU value per arm was unknown and
retained (Mini pair 7, reference pair 28). The paired CPU median
bounds were 0.997×–1.092×; this short case establishes no startup
winner. All RSS and sustained counters were present.

Preparation and creation figures are the time for each runner's own
setup route, not the same internal operation. Execution is the
full measured VM advance or reference function call, not isolated
instruction-dispatch cost; the iterations timer encloses those
stages rather than adding to them. Wall includes the foreground
process and pipe. These Linux x86-64 observations apply only to the
exact owned fixture, binaries, explicit grants and external 128 MiB
address-space cap per child. They are not measurements of the normal
ToyBoxes CLI, scheduler, Python, other systems or providers.

[Exact attempt journal](attempts.jsonl), [paired summary](summary.json)
and [driver](bench.py) are retained with the preregistration. Reproduce
only in a trusted private Linux lab with the exact named binaries,
fixture, pinned wait4 helper, and fresh operator-owned scratch inputs. No profiler, interpreter code or default was changed.
