# PocketPy same-source compiler flag study

No installed runtime changes. This compares a reviewed `-Os` build of the
exact bundled PocketPy 2.2.1 guest with a same-source `-O2` build in a
separate research worktree. It does not use the CSV research guest, change a
Python module, increase a fuel or memory budget, or publish another pack.

## Method and decision gate

1. Verify the exact upstream PocketPy 2.2.1 source and WASI SDK 35.0 archive
   hashes and first-party adapter, runtime subset, CSV module and build recipe.
   Rebuild with the unchanged recipe and match all 370,569 bytes of
   `f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c`
   first. Then replace only `-Os` with `-O2`; repeat in fresh private
   staging and require identical candidate bytes. Keep flags for no OS,
   threads or DLLs, link wrappers and floating point unchanged.
2. Statically review the exact typed host ABI, enabled Wasm profile,
   actual declarations and original ToyBoxes size, shape and memory caps.
   Do not relax policies to make the candidate fit. Run the same language
   and refusal cases with both immutable guest files through an explicit
   absolute `TOYBOXES_PYTHON` selector in the same verified host binary.
   Reject any output/trap/capability change other than a benign workload
   finishing within a formerly insufficient budget with the same diagnostic
   reference output. Fuel spent can change across compilation profiles;
   exact quotas do not.
3. Compare one-shot fresh process boot, the existing JSON/VFS report and the
   CSV report using the same per-case input, CPU weight, memory and literal
   lifetime fuel default. Run 21 adjacent alternating pairs per case after
   conformance. Separate normal completion from a diagnostic failure;
   compare measured wall, child CPU, peak per-process RSS and deterministic
   fuel. The per-child Linux 128 MiB address-space cap is not a provider or
   whole-host guarantee.
4. Report raw Wasm file size and a single-entry deterministic compressed
   equivalent with fixed format/level. Current Pack 1 is a ZIP_STORED
   artifact and is not replaced, so the compressed comparison is a separate
   size model, not a measurement of an updated Pack 1 download.

Preregistered screen for even considering a separate follow-up profile:
both shipped report cases should use at least 15% less fuel, and neither
should have a material median/p95 wall or peak RSS regression. Treat more
than 20% extra compressed guest bytes, more than 10% worse median/p95
wall or an RSS increase above 512 KiB as an explicit trade-off requiring
separate approval, not a default upgrade. Any refusal, quota or semantic
regression blocks the profile. An experimental result is not permission to
switch the embedded guest, alter Pack 1 or claim CPython or Discord support.

## Exact build inputs and outputs

The builder stages verified local [PocketPy 2.2.1](https://github.com/pocketpy/pocketpy/releases/tag/v2.2.1)
and [WASI SDK 35](https://github.com/WebAssembly/wasi-sdk/releases/tag/wasi-sdk-35)
archives without downloading from either. It checks the original 15-file
runtime digest inventory and the original rebuild recipe before invoking the
local pinned toolchain. The recipe invoked from a trusted checkout was:

```sh
work=$(mktemp -d /tmp/toyboxes-optlevel.XXXXXXXX)
python3 scripts/rebuild-pocketpy-optlevel-study.py \
  /path/to/pocketpy-2.2.1.tar.gz /path/to/wasi-sdk-35.0-x86_64-linux.tar.gz \
  --out "$work/pocketpy-O2.wasm" > "$work/build.json"
```

The baseline rebuilt byte-for-byte as the checked-in f203 guest. Two
separate candidate compilations were byte-identical. Linux x86-64 and
Python 3.12.16, the same pinned SDK, unchanged C/Python code and original
source/notice inventory. These are local reproducibility observations, not
independent platform builds or signer attestations.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| PocketPy source archive | 2,670,258 | `077a6df5d9adc5bdcb1f1f59f9e5910ee2d1b16ab62816f58b1d152baaa20287` |
| WASI SDK archive | 195,366,330 | `92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72` |
| Rebuilt original guest, `-Os` | 370,569 | `f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c` |
| Repeated candidate guest, `-O2` | 407,168 | `3b2c4d6946bfd4c211f0fca660b4b0fc27c191ea588c85ae410c5256dda0dfde` |

The one-flag recipe digest is
`5fc7cc7805a0c47e4aa0e80a53f5967db962e37099df59f531e03688a3adfed3`.
No updated guest bytes are committed here, and the checked-in Pack 1
inventory and checked-in Wasm remain intact.

## Independent structural check

The direct binary comparison found the same five typed capability imports:
`toyboxes.source` and `toyboxes.log` have two i32 arguments and one i32
result; `toyboxes.env`, `toyboxes.read` and `toyboxes.write` have four
i32 arguments and one i32 result. Only `memory` and `_start: () -> ()`
are exported. There is no start section and no WASI, network or other
import. The Wasm32 memory remains nonshared, 18 initial 64 KiB pages and
no declared maximum (the host applies the existing limiter). The module
table stays at 420 entries. These declarations are not process memory.
The original 7,070-byte CSV source and 12 source strings from the
verified upstream library remain present byte-for-byte in both modules.

| Shape | `-Os` | `-O2` |
| --- | ---: | ---: |
| Defined functions | 1,017 | 997 |
| Code bytes, excluding body count | 271,327 | 307,866 |
| Largest function body (bytes) | 18,265 | 18,833 |
| Data payload (bytes) | 96,992 | 97,088 |
| Initial memory / table | 18 pages / 420 entries | 18 pages / 420 entries |

The code grew 13.47% while the number of functions decreased. Both modules
fit the existing byte, function, local, body, table and initial memory
requirements of the reviewed cases. This establishes neither metering
equivalence nor a latency/RSS improvement; those are separate runtime checks.

## Check and measure with the pinned host

Use the known GNU Linux x86-64 ToyBoxes executable from the pool diagnostics
checkpoint. The evidence uses host SHA-256
`7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86`.
A locally built executable that differs from this byte hash is not the exact
reference in this comparison. Neither measurement uses the host's bundled
guest implicitly. The scripts stage both exact guests into private paths
and select each explicitly.

From the repository root, with the candidate in `$work/pocketpy-O2.wasm`
from the preceding build:

```sh
host=/path/to/verified/toyboxes
python3 scripts/check-pocketpy-optlevel.py \
  --binary "$host" --candidate "$work/pocketpy-O2.wasm" \
  --build-record research/pocketpy-optlevel/build.json \
  --abi-record research/pocketpy-optlevel/abi.json
cc -std=c11 -Os scripts/bench-rss.c -o "$work/bench-rss"
hash() { sha256sum "$1" | awk '{print $1}'; }
python3 scripts/bench-pocketpy-optlevel.py \
  --host "$host" --os runtimes/python/pocketpy.wasm --o2 "$work/pocketpy-O2.wasm" \
  --o2-sha256 "$(hash "$work/pocketpy-O2.wasm")" \
  --build-record research/pocketpy-optlevel/build.json \
  --rss-helper "$work/bench-rss" --rss-helper-sha256 "$(hash "$work/bench-rss")" \
  --rounds 21 --output "$work/paired.json"
```

The evidence JSON files contain hashes and structural results, not
redistributed interpreter binaries. The timing lanes use 1 core of ToyBoxes
fuel pacing for both guests, with identical respective 9/10/32 MiB logical
memory configurations. There is no `--fuel` flag; the 100 million lifetime
cap is the ordinary default. Neither the logical allocations nor 1 core of
pacing mean an OS CPU/RSS guarantee.

## Independent functional checks

The exact artifacts passed 20 matched functional categories on the
verified GNU Linux host. Both ran the ordinary JSON/VFS and CSV reports,
an independent known integer result, the older CSV corpus, and a Unicode
JSON control. Each kept the fuel failure, malformed source/CSV refusals,
explicit missing/relative-runtime refusals, byte limits, and refusals
for `os`, `socket` and `asyncio` imports. Input files, host environment
selection and absent pool state remained unchanged.

Same ordinary output did **not** imply equal fuel. The shipped JSON report
went from 15,560,953 to 19,201,178 units (+23.39%); the shipped CSV report
went from 37,955,789 to 44,230,550 (+16.53%). The pinned 100-row sum
still failed with `E_FUEL` on both at the unmodified default; the
experiment did not raise that limit to obtain success.

Functional evidence SHA-256:
`9495f8fa86111bebe8f212c9cc8e94a34f35d65bce4aa96285f90893871ee95d`.

## Paired latency, memory and distribution result

All 168 timed child processes finished with the same checked output and
the unchanged lifetime limit. Twenty-one adjacent pairs per profile used
the exact pinned host and equal 1-core pacing. The numbers below are
`-Os` / `-O2`. RSS is the maximum measured for an individual process
via Linux wait4, summarized by median; child CPU includes startup,
preparation and execution, while process wall includes pacing.

| Time/size observation | `-Os` | `-O2` |
| --- | ---: | ---: |
| Shipped JSON wall median / p95 (ms) | 83.955 / 96.010 | 98.776 / 106.510 |
| Shipped JSON median child CPU (ms) | 24.698 | 25.218 |
| Shipped JSON median peak RSS (KiB) | 5,064 | 5,208 |
| Shipped CSV wall median / p95 (ms) | 174.854 / 182.496 | 205.409 / 220.549 |
| Shipped CSV median child CPU (ms) | 30.601 | 32.630 |
| Shipped CSV median peak RSS (KiB) | 5,184 | 5,284 |
| Raw guest bytes | 370,569 | 407,168 |
| DEFLATE-9 compressed member bytes | 126,669 | 134,353 |
| One-member ZIP bytes | 126,793 | 134,477 |

Boot wall increased 16.13% while its median child CPU decreased 8.55%.
The integer mix finished with the correct `3591194769` on both; median
wall rose 10.85% and child CPU rose 8.85%. These are not comparable to a
native C benchmark. More metered work increases pacing overhead as well
as changing executed instructions and preparation. This study does not
attribute all latency changes to a single cause.

The compressed model used a single `pocketpy.wasm` member with identical
name, timestamp, mode and compression level, Python 3.12.16 and zlib
1.4. Compressed member size increased 7,684 bytes (6.07%); raw size
increased 36,599 bytes (9.88%). These are neither total package sizes
nor changes to the original stored ZIP.

**Keep `-Os`.** The `-O2` guest retained the reviewed behavior and
capabilities, but both report fuel counts increased rather than falling
by the preregistered 15%. Both report wall medians rose around 17.5%, with
p95 above the allowed screen, and `-O2` was larger. Peak RSS increases
stayed below the 512 KiB threshold. Do not replace the bundled guest or
publish a replacement Pack 1, and do not raise default fuel.

Raw paired evidence SHA-256:
`f945a3f1c398433435e654ac412f5f43abd25985bf416c0bdd4245f42eaf8179`.
