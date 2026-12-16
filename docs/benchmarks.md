# Linux CLI measurements

These binaries predate the experimental connected SDK and portable archives.
See the [batch benchmark](bench-batch.md) for 1, 2 and 4 guests on the
later portable build. For the separate fixed raw-Wasm workload and test-only
phase decomposition, see [the mixed-batch study](wasm-phase-study.md). For
a same-binary comparison of one start versus sequential starts, see
[the independent-job batch workflow](wasm-batch-usage.md).

These results describe the 0.1.0-alpha.1 release profile on Debian 13,
x86-64 GNU/Linux, Rust 1.100.1. The CLI ran as a non-root user with no
effective Linux capabilities, no-new-privileges and a seccomp filter.
No hosting account or privileged resource controller was used.

The two small workloads completed under a **128 MiB per-process virtual
address-space ceiling**. That is not a test of a machine with only 128 MiB
of RAM, a provider's whole-app limit, a worst-case workload or multiple
full-size guests. The ceiling was applied by the test harness, not by
ToyBoxes. See [the resource model](isolation.md) and [platform status](audit.md).

## Results

The default executable includes the 363,471-byte PocketPy guest. The slim
executable omits it. Sizes are stripped, uncompressed, and exclude guest
examples and license documents.

| Build | Bytes | SHA-256 of local benchmark executable |
| --- | ---: | --- |
| Default | 2,309,904 | `71d9b8cb2c6d6aaf9c8bd070223ff6a9d3832d338ea2baf4dff8f42b571e5a01` |
| Slim | 1,946,496 | `c353217325657f0f0ab796650e1c1bbad85ef4c5b5e5eddad736067f55c88848` |

Each row represents 20 fresh invocations of `toyboxes run … --json`.
Times are in milliseconds; p95 is the 19th sorted sample. The CPU column
is mean user plus system time in the child. The 128 MiB timing rows include
the `prlimit` launcher. Guest memory is the configured envelope, not RSS.

| Build / guest | Address-space limit | Guest memory | First | Median | p95 | CPU |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Default / hello.wasm | None added | 64 MiB | 2.15 | 1.60 | 2.33 | 1.55 |
| Default / main.py | None added | 64 MiB | 273.34 | 280.21 | 309.94 | 34.14 |
| Default / hello.wasm | 128 MiB | 64 MiB | 3.09 | 2.50 | 3.09 | 2.32 |
| Slim / hello.wasm | 128 MiB | 64 MiB | 2.98 | 2.44 | 3.12 | 2.33 |
| Default / main.py | 128 MiB | 32 MiB | 276.30 | 286.01 | 360.50 | 38.98 |

The [Wasm example](../examples/hello.wat) logs a greeting. The [Python
example](../examples/python/main.py) filters five readings and round-trips
JSON through a private file. Both used the default 250 millicores. The
reported wall time includes process startup, validation, translation,
initialization, execution, scheduler waits, JSON output and exit. The first
sample is not necessarily a cold disk read. These are observations on a
shared host, not timing guarantees or a ranking of the two builds.

In a separate single invocation for each constrained row, the Linux
[wait4](https://man7.org/linux/man-pages/man2/wait4.2.html) child
[maximum resident set](https://man7.org/linux/man-pages/man2/getrusage.2.html)
was **2,448 KiB** (default Wasm), **2,456 KiB** (slim Wasm), and
**5,428 KiB** (default Python). The guest outputs were
`Hello, ToyBoxes!` (70 fuel) and `Above 30 : [33, 37]` (15,622,631 fuel).
These are process-level high-water observations, not separate measurements
of guest memory, interpreter overhead or remaining headroom. A small C
launcher avoids including the Python timing harness's larger pre-exec
footprint.

## Reproduce

Use the same toolchain and a clean checkout. Build paths, toolchains, system
libraries and CPU load can change hashes, sizes and measurements. Python 3.9+
runs the optional timing harness. The Linux-only constrained runs use
`prlimit` to set [RLIMIT_AS](https://man7.org/linux/man-pages/man2/getrlimit.2.html).
Neither tool is needed to run ToyBoxes.

```sh
cargo build --release --locked
cargo build --release --locked --no-default-features --target-dir target/slim
python3 scripts/bench.py
python3 scripts/bench.py --guest examples/python/main.py
python3 scripts/bench.py --as-mib 128
python3 scripts/bench.py --as-mib 128 --binary target/slim/release/toyboxes
python3 scripts/bench.py --as-mib 128 --guest examples/python/main.py --memory 32MiB
```

For separate Linux RSS measurements, use a private scratch home that has
not been initialized. The optional C helper applies the 128 MiB ceiling to
its child before starting the CLI; it is never linked into the runtime.

```sh
cc -std=c11 -Os scripts/bench-rss.c -o target/bench-rss
unset TOYBOXES_PYTHON
export TOYBOXES_HOME="$(mktemp -d)/home"
target/bench-rss target/release/toyboxes run examples/hello.wasm --json
target/bench-rss target/slim/release/toyboxes run examples/hello.wasm --json
target/bench-rss target/release/toyboxes run examples/python/main.py --memory 32MiB --json
```
