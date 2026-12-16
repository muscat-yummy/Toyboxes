# Faster plain-text report output

The human CLI now writes contiguous UTF-8 spans instead of formatting
each normal character separately. It uses the same escape rule and
printable bytes, adds a final line feed under the same conditions, and
propagates I/O errors. Write boundaries can change; a failing writer
need not see the same partial prefix. This does not add new terminal
sanitization, change JSON or stored logs, or change any guest behavior,
capabilities, fuel or resource accounting.

## Exact bounded comparison

Two fresh, equivalent locked Rust 1.100.1 Slim release builds on
Linux x86-64 GNU: the stock [04c10110 source](https://github.com/muscat-yummy/ToyBoxes/commit/04c1011081bc0a1dcd077896f5c360cd15cc5f05)
and the candidate. Fresh owned directories, no pool, empty PATH,
per-child external 128 MiB virtual address-space cap, the same
8 MiB/0B/1core guest settings and unchanged default fuel. The elapsed
timer includes the launcher, native CLI and complete capture into a
pipe. It is not a microbenchmark or a terminal display measurement.

The main fixture emits an ordinary 46,653-byte TSV report: 1,008
synthetic hourly rows from six stations over seven days, with
measurements and bilingual station labels. It uses one existing
bounded log call, no filesystem access, and the same module on both
builds. The station JSON output also matched the exact stock envelope
and 2,987 fuel. All 246 child outputs matched the respective exact
oracles in 41 alternating pairs each for the large human report,
short greeting, and same-report JSON control.

| CLI case | Baseline / candidate median wall | Paired median wall change | Median peak process RSS |
| --- | --- | --- | --- |
| Station, human | 3.918 / 2.484 ms | 1.445 ms lower (37.79%) | 2,492 / 2,492 KiB |
| Greeting, human | see receipt | 0.024 ms higher (1.20%) | 2,364 / 2,364 KiB |
| Station, JSON | see receipt | 0.040 ms higher (1.69%) | 2,492 / 2,492 KiB |

Paired medians above are computed on the differences or percentages
within each matched pair; they are not differences or ratios of
separate medians. The human report's wall p95 was 4.542 → 2.988 ms.
All 41 human report pairs were faster by elapsed time, and 40 proved
faster in both wall and whole-child CPU. CPU median paired savings
were conservatively bounded at **1.379–1.407 ms (47.87–48.05%)**.
Two CPU readings across the entire series were unavailable, not
measured zeros: they stay in the receipt and are treated pessimistically
for gates. No RSS readings were unavailable; peak process RSS is
not system memory usage or a configured limit.

The [preregistered criteria](../research/output-speed/preregistration.md)
all passed. The greeting p95 was 3.260 → 2.830 ms; JSON p95 was
3.000 → 3.380 ms, within the fixed guard (0.5 ms and 10%).
The JSON CPU paired median increased by 0.053 ms (3.27%), also
within the guard. These observations support the change for this
plain-output workload, not a general speedup for short jobs, JSON,
guest execution or other hosts. No syscall-count, provider, or
cross-platform performance claim.

## Reproduce

The [build identities](../research/output-speed/build.json) and
[path-free paired receipt](../research/output-speed/paired-41.json)
pin both executables, generator inputs, helper and output. The full
driver accepts only the exact measured GNU executables, not arbitrary
files with the same version label. Generate the fixed fixture in
a new private directory, using the repository's existing assembler:

```sh
work="$(mktemp -d)"
python3 research/output-speed/station-log.py --out-dir "$work/station"
cargo +1.100.1 run --offline --locked --example assemble -- \
  "$work/station/station-log.wat" "$work/station/station.wasm"
python3 scripts/bench-plain-output.py \
  --baseline /path/to/pinned/baseline --candidate /path/to/pinned/candidate \
  --station "$work/station/station.wasm" \
  --station-log "$work/station/station-log.tsv" --output "$work/paired.json"
```

The benchmark host needs Python and a C compiler for its existing
wait4 launcher; neither is a new ToyBoxes runtime dependency.
