# Rebuilt PocketPy CSV guest, research proof

This checkpoint is separate from [the in-guest source profile](csv-profile.md)
and from the sealed optional Pack 1. The default embedded interpreter,
ordinary Slim behavior, first-party runtime sources and Pack 1 artifacts
are not replaced. The candidate is an explicitly selected local Wasm
file for comparison, not a new installation or security mechanism.

The source-only measurement used the existing interpreter to compare
two implementations defined in a script. This stage holds the CLI,
job limits and fixtures constant and instead runs the real
`import csv` path in two separately selected PocketPy guests. It tests
whether the source-only result survives the normal module loader and
Wasm build.

## Rebuild independently

From a trusted checkout, use the source and toolchain files described in
[the guest rebuild guide](../runtimes/python/README.md):

- PocketPy v2.2.1 source tar SHA-256
  `077a6df5d9adc5bdcb1f1f59f9e5910ee2d1b16ab62816f58b1d152baaa20287`
- WASI SDK 35.0 Linux x86-64 tar SHA-256
  `92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72`

The candidate uses the same upstream source and SDK version,
module selection, adapter code and compile flags. In private
rebuild copies only, it substitutes the reviewed first-party
`tests/fixtures/pocketpy_csv_fast_first.py`
(SHA-256 `546ad3c38c7d0fef303ffc5daacc896edc4a67f87bd2cecac7420721c213df74`)
for `csv.py`. Rebuild the unchanged source as a control and require
the existing `f2035cbd…` result, then build the candidate twice
and compare the bytes before producing a new file. Do not rewrite the
checked-in guest or its source checksums to make a mismatch pass.

Use Linux x86-64 with Python 3.12 or later for the reproduction:

```sh
python3 scripts/rebuild-pocketpy-csv-candidate.py \
  /path/to/pocketpy-2.2.1.tar.gz /path/to/wasi-sdk-35.0-x86_64-linux.tar.gz \
  --out /path/to/new/csv-candidate.wasm
```

The helper accepts already acquired local archives, does not fetch or
install anything, and never changes the default runtime. The output
parent must exist and the output itself must not exist. Do not
redistribute the guest without the applicable existing
[upstream and linked component notices](../runtimes/python/licenses/),
ToyBoxes' MIT license and exact source provenance.

## Exact build and interface

The [build record](csv-rebuilt-build.json) describes the three
verified builds on Linux x86-64 / Python 3.12.16. The unchanged rebuild
matched the original frozen guest byte-for-byte. Two independent
candidate outputs also matched each other.

| Guest | Bytes | SHA-256 |
| --- | ---: | --- |
| Unchanged Pack 1 guest | 370,569 | `f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c` |
| Rebuilt fast-first candidate | 371,177 | `7c9eea20f5a269e66a728addb382b88e8396a2a2b84f6f7c8e93f3ee4b04e315` |

Independent inspection found matching type, import, function, table,
memory, global, export and element sections; only the code and data
sections differed. The new data contains the exact reviewed CSV
source. Both modules have these ToyBoxes imports:

- `source` and `log`: two i32 arguments, one i32 result.
- `env`, `read` and `write`: four i32 arguments, one i32 result.

Both export only `memory` and `_start: () -> ()`, with no Wasm start
section, WASI, networking or connected I/O. The same single non-shared
Wasm32 memory declares 18 initial pages and has no module-declared
maximum; the host still imposes the job's Store limiter. The table
remains at 420 slots. These shape checks are not physical RSS
measurements. Both files, including the candidate's 608 added bytes,
fit the existing two-MiB input cap. Neither has new capabilities.

The checked CLI still treats the option as explicit external Wasm.
It does not use the embedded-only preparation path, even when the
selected file matches the old embedded bytes. A failed or interrupted
build emits no successful identity; verify the final guest hash
against the successful build report before using any output.

## Imported compatibility and the unchanged fuel default

The independent Linux compatibility check used the full reviewed host
binary SHA-256
`7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86`
and both explicit guests in fresh private directories with empty
PATH. It checked the existing shared corpus and 31 bounded CSV
observations against the original import and CPython 3.12.16 on the
documented subset, preserving the pre-existing cap and supplied-header
type differences. Guest fixture execution is in ToyBoxes only; native
CPython is the separate oracle. The guest performed an expected
private VFS round trip without changing a host-side file. Relative
or missing overrides were refused, and `os`, `socket` and `asyncio`
were still unavailable. An invalid explicit override never falls
back to another interpreter.

The real imported 100-row temperature sum used the usual default
(no fuel flag) and returned the exact `count=100;sum=1954` with
**85,752,794 fuel**. Pack 1 refused the same job at default with
`E_FUEL` (99,994,804 billed); its separately labeled finite diagnostic
completion required 124,695,688. The more computationally involved
100-row checksum workloads still return `E_FUEL` on both guests at
default. At an explicitly higher finite allowance their exact
checksum matched; imported reader fuel was 142,490,284 → 103,519,767
and DictReader 235,121,957 → 167,632,208. This does not promise that
all 100-row inputs fit.

The normal three-reading sample returned the same lines at 9 MiB
logical allocation; billed fuel changed 37,955,789 → 36,829,451.
The pinned [archived static Slim](static-host-acceptance.md) also
ran that sample with the explicit candidate and still returned
`E_PYTHON_RUNTIME` with the override unset. The check uses an
external 128 MiB virtual address-space ceiling per Linux child,
not an aggregate physical cap or a real provider test.

Run the local independent gate with the matching trusted executable
and the candidate produced above:

```sh
python3 scripts/check-csv-imported.py \
  --binary /path/to/pinned/toyboxes \
  --candidate-wasm /path/to/new/csv-candidate.wasm \
  --build-record docs/csv-rebuilt-build.json \
  --candidate-csv tests/fixtures/pocketpy_csv_fast_first.py
```

Use `--static-slim-archive /path/to/archived-static-slim.zip` to
include the independently pinned existing static Slim archive smoke.
Do not treat this proof as CPython, native Windows/macOS, pip,
general packages or Discord compatibility.

## Reproduce matched imported timing

Use the existing Linux `wait4` launcher and the same trusted host:

```sh
work="$(mktemp -d)"
cc -std=c11 -Os scripts/bench-rss.c -o "$work/bench-rss"
python3 scripts/bench-pocketpy-csv.py \
  --binary /path/to/pinned/toyboxes --rss-helper "$work/bench-rss" \
  --guest-candidate /path/to/new/csv-candidate.wasm \
  --guest-candidate-sha256 7c9eea20f5a269e66a728addb382b88e8396a2a2b84f6f7c8e93f3ee4b04e315 \
  --rounds 15 --output "$work/imported.json"
```

For the separate count/sum workload, use the same inputs with
`--sum-only --rounds 9 --output "$work/sum.json"`. An import-timing
control and a no-CSV control are included in the main paired run.
Fresh backend processes share the same logical memory/CPU settings
and per-process address-space ceiling. Time includes input loading,
Wasm preparation, configured grant cadence and the report. The
measurement does not establish latency or memory limits for a
provider, a future runtime version or another guest.

### Matched local result

The main run repeated 15 alternating rounds across the 18 phase/lane
cases (270 measured commands). The separate sum run used nine rounds.
All repeated terminal outcomes, fuel counts and expected output hashes
matched their preflights. These are medians of complete fresh-process
commands. The p95 columns are nearest-rank observed maxima at these
small sample counts, not a reliable long-tail estimate.

| Both successful at the same allowance | Fuel baseline → candidate | Median wall ms | p95 wall ms | Median process peak RSS KiB |
| --- | ---: | ---: | ---: | ---: |
| 100-row count/sum (300M diagnostic) | 124,695,688 → 85,752,794 | 540.289 → 377.710 | — | 5,248 → 5,172 |
| 100-row list checksum (300M diagnostic) | 142,490,284 → 103,519,767 | 622.176 → 457.226 | 643.491 → 472.962 | 5,184 → 5,132 |
| 100-row dictionary checksum (300M diagnostic) | 235,121,957 → 167,632,208 | 1,013.288 → 727.605 | 1,038.205 → 744.705 | 5,244 → 5,200 |
| Shipped three-row report (100M default) | 37,955,789 → 36,829,451 | 178.486 → 174.062 | 192.671 → 189.530 | — |

At the unchanged default the candidate count/sum completed every time
(377.008 ms median), whereas the old file failed every time; the failure's
elapsed time is not being counted as a comparison speedup. The mixed
reader wall medians were nearly equal (200.473 → 200.651 ms), with a
small improvement for mixed DictReader (221.905 → 212.192 ms). Bare
import fuel rose 3.37% and median wall rose 1.86%. Its sample maximum
and the sample maximum of the no-CSV control both rose; this study does
not establish their latency tails. RSS medians were close and do not
establish a physical saving or new guarantee.

**Decision:** the separately rebuilt guest is worth optional research
trial for this specific offline CSV workload. It is not a default
replacement or a changed Pack 1. The improvement is much smaller for
the shipped three-row report, and the richer default-cap checksums
remain outside the tested fuel budget. Before considering a future
default, repeat the startup tails and ordinary non-CSV workload checks
in additional environments, keep the negative ABI/permission cases,
and publish a separately reviewed new pack revision if needed.
