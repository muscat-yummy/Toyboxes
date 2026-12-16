# Stock CPython WASI experiment

**Decision: keep PocketPy as the default and do not add stock CPython
WASI as a runtime.** The measured stock-source candidate fails several
independent ToyBoxes limits. Stripping names and custom metadata did not
change those limits. These results do not rule out every trimmed CPython
build or another Python implementation. It does not add CPython, WASI, a JIT, new
host calls, or an alternative sandbox profile. The packaged interpreter
remains the [PocketPy subset](languages.md). The [independent review](cpython-review.md)
rechecks the exact artifacts and refusal.

## Inputs and procedure

The candidate is a local CPython **3.14.2** build from the
[Python.org release source](https://www.python.org/downloads/release/python-3142/).
The release source archive SHA-256 is
`ce543ab854bc256b61b71e9b27f831ffd1bfd60a479d639f8be7f9757cf573e9`.
It matched the message digest in the published Sigstore bundle; this is
an integrity check against official release metadata, not a verified
Sigstore signing chain.

The C toolchain is [WASI SDK 24.0 x86-64 Linux](https://github.com/WebAssembly/wasi-sdk/releases/tag/wasi-sdk-24),
the version in [CPython 3.14.2's WASI CI](https://github.com/python/cpython/blob/v3.14.2/.github/workflows/reusable-wasi.yml).
Observed SDK archive SHA-256:
`c6c38aab56e5de88adf6c1ebc9c3ae8da72f88ec2b656fb024eda8d4167a0bc5`.
The historical SDK release metadata supplied the artifact name and length,
not a signature or digest for this binary; the observed digest pins this
experiment's input. None of the SDK files or upstream executables are
redistributed here.

With the checked input archives extracted to a private Linux x86-64
build directory, reproduce the two-stage build from the CPython source
root. The native build interpreter is a build dependency, not the
ToyBoxes runtime. `--host-runner /usr/bin/false` prevents the build
helper from launching the cross-compiled candidate.

```sh
python3 Tools/wasm/wasi configure-build-python -- \
  --disable-test-modules --without-ensurepip 'CFLAGS=-O3 -g0'
make -j2 -C cross-build/x86_64-unknown-linux-gnu
python3 Tools/wasm/wasi configure-host \
  --wasi-sdk /absolute/path/to/wasi-sdk-24.0-x86_64-linux \
  --host-triple wasm32-wasip1 --host-runner /usr/bin/false -- \
  --disable-test-modules --without-ensurepip 'CFLAGS=-O3 -g0'
make -j2 -C cross-build/wasm32-wasip1 python.wasm
```

The CPython source has [PSF and component terms](https://github.com/python/cpython/blob/v3.14.2/LICENSE).
A proposed distributable guest would need separate review of this
CPython build and linked SDK 24 runtime notices. The PocketPy build's
SDK 35 notices alone are not that review.

The [offline inspector](../examples/inspect_guest.rs) counts core Wasm
sections, declarations and lengths. It accepts files up to 32 MiB, displays
limited names as escaped JSON, and does not validate instructions, compile or
instantiate Wasm, or load the Python library. The target is a locally produced
stock-source cross-build, not a Python.org published executable.

```sh
cargo build --locked --example inspect_guest
target/debug/examples/inspect_guest runtimes/python/pocketpy.wasm
target/debug/examples/inspect_guest /path/to/stock-python.wasm
```

Run the [measurement harness](../scripts/measure-cpython-candidate.py)
with a trusted CLI from the frozen 0.1.0-alpha.1 tree:

```sh
python3 scripts/measure-cpython-candidate.py \
  --candidate /path/to/stock-python.wasm \
  --inspector target/debug/examples/inspect_guest \
  --alpha-cli /path/to/frozen/toyboxes \
  --source /path/to/Python-3.14.2
```

The harness uses a private copy of the candidate. It checks the frozen
loader's explicit refusal only for modules larger than its hard 2 MiB
input limit. It never starts the stock guest. For smaller candidates it
skips the launcher entirely. Ordinary ToyBoxes `check-config` is not
an import/shape inspector; `TOYBOXES_PYTHON` selects a compatible ToyBoxes
Wasm guest, not a native interpreter or a generic WASI command.

For an independent check of the import gate, an ordinary one-page Wasm
fixture imported both `toyboxes.source` and
`wasi_snapshot_preview1.fd_write` with their normal signatures. It
exported an empty `_start` and memory. Selecting this small file as the
Python interpreter under the frozen CLI returned `E_IMPORT` without
a guest report. This confirms the ABI policy even without relying on
the size of the stock CPython candidate. It is not an attempt to run
its WASI calls.

## Measured artifact and gates

The linked module used SDK 24.0 Clang 18.1.2 and `wasm32-wasip1` on
Debian 13 x86-64. With two make jobs, the native configure/build steps
took 19/67 s, and the WASI configure/build took 28/65 s. These are local
build observations, not guest startup measurements.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| CPython stock-source build | 7,715,699 | `0784f1e9c06452044d76dc77ff3bb97d0350a239489df02548b18edb7970c5f5` |
| Same file with `llvm-strip --strip-all` | 7,044,624 | `c73a7b035c0ad1d1a8f9d22e4d3129fd7e1899f18975a9b2c9c87d4004a41e13` |
| Shipped PocketPy plus CSV, control | 370,569 | `f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c` |

Both CPython files returned exit 1 with `E_SIZE` and no guest report
when selected through `TOYBOXES_PYTHON`. Embedded PocketPy ran the
finite control. Later policy checks for this oversized artifact were
not reached: the following are measured structural comparisons against
the [current limits](isolation.md), not subsequent traps.

| Property | CPython, both files | PocketPy control | ToyBoxes policy |
| --- | ---: | ---: | --- |
| Defined functions | 8,803 | 1,017 | 4,096 |
| Code section bytes, excluding count | 3,991,816 | 271,327 | 1,048,576 |
| Largest function body, bytes | 163,257 | 18,265 | 65,536 |
| Data segment payload, bytes | 3,032,196 | 96,992 | 1,048,576 |
| Initial table elements | 4,625 | 420 | 4,096 |
| Entries in element segments | 4,624 | 419 | 4,096 |
| Imports | 42 WASI P1 | 5 ToyBoxes | At most 32; all must use the selected ToyBoxes ABI |
| Initial linear memory | 640 pages, 40 MiB | 18 pages, 1.125 MiB | Per-guest logical capacity, no memory64 or shared memory |

Both builds export `memory` and `_start`, and neither uses an automatic
Wasm start section. CPython's 42 imports are all
`wasi_snapshot_preview1`; there is no `toyboxes.source`. Its 8,803 defined
functions are below [Wasmi 2.0.6's strict 10,000-function
limit](https://docs.rs/wasmi/2.0.6/src/wasmi/engine/limits/engine.rs.html),
but still exceed ToyBoxes' earlier 4,096 check. No single change to the
outer file limit makes the candidate admissible.

**128 MiB design check.** Four stock instances would require 160 MiB of
declared initial guest linear memory alone, even before the engine and
host buffers. Under the existing accounting formula, a 40 MiB initial
linear memory plus the fixed 2 MiB host allowance, 2 MiB module reserve
and 1 MiB Python source reserve would need at least 45 MiB nominal per
job with no private storage. That 45 MiB is a floor before any larger
module reservation, not a proposed setting or a physical memory
measurement. A 32 MiB logical box cannot supply 40 MiB linear memory.

## What these values measure

- **Module shape** describes one particular SDK and build combination.
  Stripped size and section lengths say nothing about host translation
  time, process memory or effect of alternate link flags.
- **Declared initial linear memory** is a Wasm requirement before the
  program grows its heap, not observed RSS. The stock build configuration
  in [`configure.ac`](https://github.com/python/cpython/blob/v3.14.2/configure.ac)
  requests 40 MiB initial linear memory and a 16 MiB stack within it.
  Do not add the stack to the linear memory number a second time.
- **Stdlib source inventory** counts 1,841 Python files or **35,520,917
  bytes** from the release's `Lib/`, including tests and platform-specific
  modules. The `encodings/`, `json/`, and `re/` source directories
  are 1,421,180, 51,360 and 96,564 bytes, respectively. They are neither
  a transitive import closure nor a proposed runtime image.
- **Staged installs** for this candidate were also counted after
  `make -j2 -o all -C cross-build/wasm32-wasip1 DESTDIR="$scratch"
  COMPILEALL_OPTS=-j1 libinstall`. The resulting `lib/python3.14/` had
  **13,864,268 bytes in 700 non-bytecode files**, including 653 Python
  sources and a bundled wheel. With the native compiler-generated
  `pyc` files in three optimization modes it had **50,912,087 bytes in
  2,659 files**. This was staging, not a minimal distribution size or
  a runtime memory measurement. The wheel's presence does not enable
  `ensurepip`.
- **Configured modules** in this exact build lack `_ssl`, `_hashlib` and
  `zlib`. The configure report includes `_socket`; no socket or async
  operation was tested. Do not assume a compressed stdlib can be loaded,
  or TLS works, merely because the source tree contains Python modules
  for those APIs.
- **Observed CLI refusal** is an input check before an interpreter starts.
  It is not a failed CPython boot, a provider measurement, a memory
  allocation failure, or an observed failure at later import/shape gates.

## Same workload against native CPython

As a separate reference, the native **3.14.2 build interpreter** used by
the cross-build and the exact GNU portable ToyBoxes binary both ran the
[CSV sample](../examples/python/csv_report.py) without external inputs.
They printed the same three lines. Across two runs for each, the Linux
[`wait4` helper](../scripts/bench-rss.c) measured peak process RSS of
8,352 and 9,640 KiB for native CPython (`-I -S -X utf8`), and 5,436 and
5,444 KiB for the PocketPy guest through ToyBoxes. Each had a 128 MiB
process address-space ceiling. ToyBoxes used the sample's 9 MiB logical envelope and
37,955,789 guest fuel. These are particular binaries, not minimum or
maximum requirements. The native process did not run in ToyBoxes and is
not an isolation alternative; its RSS is **not** a CPython-WASI result.

## When to reconsider

Reopen only for a specific offline workload that PocketPy cannot support
and commits to a matching bounded package corpus. A trimmed build would
need a measured initial-memory and stack budget, precise imports and
a smallest sufficient immutable stdlib. The adapter would need separate
limits for build-time translation, guest heap, data supply and file
operations, independently verified on native supported hosts. Do not
expose the upstream development runner's source-directory preopen or
add a generic WASI environment. For a four-job target with 32 MiB reserved
out of 128 MiB for platform and operator headroom, design toward at most
24 MiB per job and measure the real whole deployment, not just a single
job. This is a design target, not a proven constraint.

See the [Python compatibility gates](python-acceptance.md), including the
separate TLS, WebSocket and async conditions for an unmodified Discord
client. None of those runtime capabilities was added here.
