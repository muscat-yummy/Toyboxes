# PocketPy CSV: measure the actual guest before changing it

This is a separate research checkpoint from the detached pack. Pack 1
and the runtime it packages remain frozen. The numbers below are for
reviewed local scripts, not benchmarks of CPython or arbitrary Python.
No default fuel, isolation limit, guest import or host capability is
changed by this profile.

The existing three-row report consumes about 38 million fuel. A prior
100-row probe needed about 182 million under a higher explicitly
supplied diagnostic budget. To distinguish interpreter/module startup
from parser and dictionary construction costs, measure a fixed print
and import control, the shipped report, and a common 100-row report
read both as lists and as dictionaries. Compare the same selected
reading result in both forms. Include a smaller quoted/Unicode case
that cannot use the simplest plain-row path.

Pin the same CLI, Wasm bytes and host for all local trials. Under a
128 MiB per-child external address-space ceiling, use fresh processes,
an empty PATH, no catalog, 9 or 10 MiB logical memory and 1 core of
configured scheduler weight. This does not pin a physical core or
establish total process resource guarantees. Record end-to-end wall
and the exact guest fuel separately. Attempt the normal 100 million
fuel cap first. If it refuses with `E_FUEL`, a separately labeled run
with a larger finite allowance can count the required work. Do not
treat that measurement as default compatibility or change the default.

For an algorithm experiment without a guest rebuild, include the
current and candidate versions of ToyBoxes' first-party CSV Python
source in separate otherwise identical local guest scripts, using the
same reviewed interpreter bytes. This isolates the source change more
fairly than comparing embedded import against an inline candidate.
These inline numbers are not numbers for a packaged stdlib import.

## Gate before a pack or engine change

- Require at least 15% lower deterministically reported fuel on the
  targeted representative workload and an improvement in paired median
  elapsed time under the same settings. Do not claim a working 100-row
  default-budget workload unless the actual default run returns the
  independent expected result.
- Preserve supported results, type and order of columns, header inference,
  duplicate keys, missing/extra cells, blank lines, line count, quoted
  delimiter/escaped quote/CRLF/Unicode handling and strict-mode errors.
  Compare with the reference on the documented subset and keep the
  existing smaller API and local resource limits. Record pre-existing
  incompatibilities instead of silently broadening them.
- Preserve the 4,096-character field, 16,384-character record including
  line endings, and 128-column ceilings with admission/allocation checks
  remaining bounded. Ordinary boundary denials should not be replaced
  by late fuel exhaustion in tests that previously reached a CSV error.
- Only if a fixed, separately reproducible guest build preserves the
  exact interface and confirms parity and a useful improvement would a
  new pack revision be worth proposing. Do not change the frozen pack
  or adopt a different interpreter based on a source-only comparison.

## Baseline problem reproduced

The exact Linux GNU CLI SHA-256
`7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86`
ran the reviewed PocketPy Wasm
`f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c`
as an explicit guest. The new 100 ordinary source lines contain
three small fields each. The expected checksum comes from the known
decoded records and is checked in both list and dictionary form.
This is not the earlier 181.6-million-fuel input.

| Case | Result at 100M fuel | Billed fuel on completion |
| --- | --- | ---: |
| Print without CSV | Returned | 13,766,640 |
| Import CSV then print | Returned | 22,514,334 |
| Existing three-row report | Returned | 37,955,789 |
| 100 ordinary rows, reader | `E_FUEL` | 142,490,284 (300M diagnostic only) |
| 100 ordinary rows, DictReader | `E_FUEL` | 235,121,957 (300M diagnostic only) |
| Five mixed quoted/Unicode rows, reader | Returned | 43,123,894 |
| Same mixed rows, DictReader | Returned | 48,036,602 |

The 100-row cost difference includes dictionary construction **and**
the different work of accessing fields in the report. It is not a
measurement of one parser subroutine.

All 135 measured commands (15 per case/allowance) repeated their expected
outcome and logged the same fuel and output. Wall medians in the order
above were 73.471, 113.669, 176.285, 615.927, 1,015.085, 199.456 and
222.703 ms. The two default-cap refusals took 443.007 and 438.772 ms
median. Observed peak-RSS medians across these imported cases were
roughly 5,000–5,260 KiB. With 15 observations the reported nearest-rank
p95 is the maximum, not a robust tail estimate. Wall time includes
the interpreter, preparation, startup and the configured grant pacing.

## Reproduce the profile

On Linux, from this checkout, compile the tiny existing measurement
launcher and use the pinned trusted CLI build:

```sh
work="$(mktemp -d)"
cc -std=c11 -Os scripts/bench-rss.c -o "$work/bench-rss"

python3 scripts/bench-pocketpy-csv.py \
  --binary /path/to/pinned/toyboxes \
  --rss-helper "$work/bench-rss" \
  --rounds 15 --output "$work/imported.json"
```

`--inline-candidate /path/to/reviewed-csv.py` selects a pair of
otherwise identical inline source cases, one using the current CSV
source and one the proposed source. Both first get the normal allowance;
if either exhausts it the shared finite diagnostic allowance is
reported separately. Host CPython is used only to check the trusted
fixture/oracle, not to run an experimental CSV implementation.

## Rejected shortcut before timing

One candidate moved quoted-row scratch initialization down into the
first quoted transition inside the same function. Combined with a
short-row path and direct dictionary iteration, its ordinary inline
cases used less fuel. However, the independent check of the existing
legitimate lenient EOF fixture caught a guest `NameError` while
finishing an unterminated quoted field. The current module and inline
current source accepted that fixture. The faster-looking candidate was
rejected before paired timing or a guest rebuild. Keep the reference
gate even for changes that look like allocation-only refactors.

The measured alternative is stored separately as
[`tests/fixtures/pocketpy_csv_fast_first.py`](../tests/fixtures/pocketpy_csv_fast_first.py),
SHA-256 `546ad3c38c7d0fef303ffc5daacc896edc4a67f87bd2cecac7420721c213df74`.
It first checks the physical line. An exact short built-in string can
produce no more than 128 cells, so that case needs no separate delimiter
count or per-field length recheck. Longer or non-exact cases still
go through the checked path. Quoted records have a separate continuation
that initializes their row/field buffers before the EOF handler can use
them. The dictionary loop walks the live header list directly rather than
using the Python implementation of `enumerate`. It does not cache a map
between records.

The smaller short-path plus dictionary alternative preserved all cases
too, but reduced representative inline 100-row reader fuel by only
13.25% while the selected candidate lowered it **27.36%**. The selected
dictionary case lowered fuel **28.70%**. Both still exceeded the unchanged
100M cap on the checksum workload. Five mixed records used 0.78% and
3.74% less fuel; defining the candidate module without processing a row
used 3.49% more fuel. An independent semantic run checked the original
shared report corpus plus 31 bounded observations, including lenient EOF,
record/field/column exact and plus-one, and mutable headers. It distinguished
the existing subset's ten quota differences and a baseline difference:
supplied header tuples are copied to lists rather than kept as tuples.
No shipped runtime sources or guest bytes are changed by this checkpoint.

Fifteen alternating repetitions per inline case/allowance gave 210
measured processes. The completed checksum rows below use the separate
300M diagnostic probe, not a new default. Values are baseline → proposed:

| Paired case | Fuel billed | Median wall ms | Observed p95 wall ms | Median peak RSS KiB |
| --- | ---: | ---: | ---: | ---: |
| Ordinary 100-row reader checksum | 142,259,820 → 103,341,580 | 615.847 → 457.910 | 650.642 → 479.260 | 5,268 → 5,268 |
| Ordinary 100-row DictReader checksum | 234,925,452 → 167,508,261 | 1,008.184 → 729.822 | 1,092.773 → 760.931 | 5,268 → 5,268 |
| Mixed quoted/Unicode reader | 43,050,763 → 42,715,865 | 199.275 → 198.728 | — | — |
| Mixed quoted/Unicode DictReader | 47,968,997 → 46,173,956 | 219.709 → 215.299 | — | — |
| Define CSV source, no rows processed | 22,457,545 → 23,240,292 | 113.102 → 115.230 | — | unchanged median |

Output hashes matched across the paired lanes. Billed fuel and the two
default-cap refusals repeated within each applicable lane. Child CPU medians for the completed reader
and DictReader rows were 48.911 → 44.614 and 68.541 → 59.190 ms. The
scheduler's configured grant cadence is part of the elapsed difference;
none of these measures is a host CPU-time guarantee. There is no observed
peak-RSS improvement on the two completed ordinary rows.

### A real 100-row report that fits the unchanged budget

A separate `--sum-only --rounds 0` run used the same 100 ordinary
physical data lines and the list reader, then counted the rows and
summed the parsed temperatures. It did not perform the checksum
body's extra per-row arithmetic and field-length reads. The independent
expected line was `count=100;sum=1954`. At the actual CLI default
(with no fuel flag), current inline CSV returned `E_FUEL` at 99,997,309
billed units and the proposed inline CSV produced that exact output with
**85,550,304 fuel**. With the separate 300M diagnostic allowance, both
finished: 124,532,126 → 85,550,304 billed units, a **31.30%** reduction.
This was one deterministic preflight per lane/allowance, not an elapsed
benchmark. It does not make the richer checksum report default-compatible
or show a speedup for an arbitrary 100-row input.

The separated candidate clears the source-only improvement and reference
gates. A separately rebuilt guest and built-in-import measurements
are still required before considering a new pack or default release.
