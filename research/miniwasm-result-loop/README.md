# Bounded scalar result loops in MiniWasm

This compatibility experiment changes neither the ToyBoxes runtime nor
the unchanged Wasmi reference. The exact starting point is public
dc9d6051b0cfe8b71e6198f4fd0ead4e56f29b0f (tree
d81976b06c7e125e644f9bd908ef33d0060e23db).

A zero-parameter `loop` may now declare one inline i32 or i64 result.
Its matching normal `end` checks exactly one correctly typed value
above the entry floor. A taken loop backedge has **zero** payloads:
drop temporaries to the loop floor, retain the loop frame and jump
back into its body. A conditional branch that is not taken consumes
only the condition. Integer operations and frame checks are otherwise
unchanged; no optional validator flags, loop parameters, indexed or
multi-result signatures, table branches to loops, memory, imports,
host functions, or resource changes. Existing one-unit-per-reached
operation accounting stays active across pauses and after a terminal
return or trap. The 16 KiB module, 1,024 decoded operations, 4 args,
16 total local slots, 128 operand slots and 16 explicit labels stay fixed.

## One useful bounded workload

[Heating degree-days](../../examples/miniwasm-fixtures/heating-degree-days.wat)
uses a synthetic integer annual temperature curve and adds one actual
heating deficit per modeled day. The result is tenths of a degree
times days, not a real forecast. It takes up to 3,660 days and returns
the accumulated i32 as the loop result on its fallthrough. With zero
days it returns zero before the loop. The model validates its inputs
with ordinary bounded integer checks.

See the [preregistered contract and cases](prereg.md), [independent
closed-period oracle](oracle.py) and [fixture seal](fixture-seal.json).
The exact same 166-byte Wasm module, SHA-256
64972f4c8bc878a4bbc0943eab015f13fae49e11dfcb060e1ac4503f7ec545d9,
can be regenerated with the existing reviewed assembler.

## Focused suite: 30 pass, one exploratory assertion fails

The sole targeted native run executed 31 tests. All 30 required tests
passed, including matched MiniWasm/Wasmi results, MiniWasm exact small
and long slices, taken and untaken loop branches, i64 prefix retention,
and excluded neighboring forms. **The overall run exited nonzero.**
The extra, Wasmi-only test made an assumption about total fuel across
different grant partitions. On the annual fixture, both reference
paths returned 17,370 and the resumed path paused at least once;
the observed same-engine totals were **16,251** for the fresh single
allowance and **15,355** for the replenished schedule (initial 127).
That failed the equal-charge assertion. This does not establish a
Wasmi issue or explain the cause. Do not assume cross-partition or
cross-engine fuel equivalence from these results.

The [full original stdout](focused-qa.stdout.txt) and [QA receipt](focused-qa.json)
preserve the 30-pass/1-fail outcome. The exact optional check is
preserved [unapplied](optional-wasmi-charge-test.patch) against the kept
conformance source, not silently revised into a pass. The required
test bodies are unchanged; no test was replayed on the kept source,
so there is no separate full-suite green claim.

The **single-grant Wasmi CLI** is a separate entry point from that
exploratory test. Its annual charge below was 15,355. Do not substitute
that number for the exploratory fresh run's 16,251, or infer that the
CLI reproduces a slice schedule.

## Required native CLI witness: all 19 observations pass

Exact stock MiniWasm refused this module at preparation
(`miniwasm_unsupported`), then the new MiniWasm and the unchanged
Wasmi reference processed the same immutable fixture under an explicit
1,000,000-unit allowance each:

| Input (base, amplitude, threshold, days) | Exact outcome | MiniWasm IR steps | Wasmi CLI fuel units |
|---|---:|---:|---:|
| −30, 180, 100, 365 | 17,370 | 14,629 | 15,355 |
| −30, 180, 100, 3,660 | 174,964 | 146,429 | 153,745 |
| 20, 0, 150, 365 | 47,450 | 14,629 | 15,355 |
| 150, 200, 100, 365 | 0 | 14,629 | 15,355 |
| −30, 180, 100, 0 | 0 | 26 | 27 |
| −300, 50, 50, 7 | 2,447 | 309 | 319 |
| −30, 180, 100, 3,661 | unreachable | 21 | 26 |
| −30, −1, 100, 365 | unreachable | 21 | 26 |

The MiniWasm fuel is `29 + 40 × days` when positive, 26 for zero,
and 21 for either ordinary input trap, matching static accounting.
The focused tests checked the same totals with bounded repeated
7/127-unit MiniWasm grants and a large grant; short cases also used
one-step slices. Separate exact step tests crossed the nested loop
backedge and matching `end`, including zero grants and sticky terminal.
The native CLI is not a resumability interface. In each CLI the annual
case with one less than its own successful charge exhausted rather than
returning (MiniWasm grant/used 14,628; Wasmi grant 15,354, used 15,313).

See [build identities](build.json), [CLI attempt ledger](cli-attempts.jsonl)
and [proof](cli-proof.json). Pinned local GNU x86-64 release examples used
Rust 1.100.1, locked and offline; exact CLI per-child 128 MiB external
address-space cap, nonroot Linux, empty PATH, no persisted state. This
is coverage evidence only: no timings (runner timing fields were not
retained or interpreted), no new performance claim, and no proof for
Windows, macOS, general Wasm, or untrusted guests. Neither engine's
unit can be used to infer elapsed work.

To reproduce the fixture in an owned lab, assemble the tracked WAT
with `examples/assemble.rs` and verify its hash. Build the stock MiniWasm
example from the exact parent and the candidate and Wasmi examples from
this source in separate locked GNU targets. The supplied
[`prove-cli.py`](prove-cli.py) verifies given exact runner hashes and
uses the pinned external wait4 launcher only to impose the process
cap. Its persisted records are results and fuel, not benchmark samples.
