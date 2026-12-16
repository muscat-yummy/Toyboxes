# Linux batch benchmark

`scripts/bench-batch.py` measures one managed CLI process starting 1, 2 and
4 copies of a finite guest. Each row uses a fresh temporary pool sized exactly
for its batch. All registrations must report success, and each pool must have
zero running jobs and zero used reservations afterward.

From the source tree, with Python 3.9+ and a C compiler on Linux:

```sh
python3 scripts/bench-batch.py \
  --binary target/release/toyboxes \
  --guest examples/python/main.py
```

Use `--guest examples/hello.wasm` to test a slim build. The tool compiles
the small, Linux-only `scripts/bench-rss.c` helper with `CC` (default `cc`).
To use an existing helper built from the same source, pass
`--rss-helper /path/to/bench-rss`. No C compiler or host Python is required to
run ToyBoxes itself. Use an executable and guest you trust; `TOYBOXES_PYTHON`
is cleared to measure the selected binary's embedded interpreter.

Defaults are 32 MiB logical memory, 32 KiB private storage, 250 millicores and
100 million lifetime fuel per guest. Override these with `--memory-mib`,
`--storage-kib`, `--cpu-millicores` and `--fuel`. Each row uses the same
guest bytes and an empty environment. The JSON identifies the binary and
workload by SHA-256 and records elapsed wall time, per-guest fuel, total fuel
and peak resident set size (RSS) of the one CLI process.

The launcher applies a 128 MiB virtual address-space ceiling (`RLIMIT_AS`)
and uses Linux `wait4` for process RSS. Timing includes process startup,
translation, scheduling, guest execution, foreground report persistence and
output; registration, stats checks and compiler setup are outside the timed
interval. This is one observation per batch, not a latency distribution or a
cold-storage test. Logical reservations, virtual address-space ceilings,
peak RSS and provider whole-application limits are different quantities.
Results do not measure concurrent independent CLI processes, worst-case
guests, hard CPU time, or a real hosting account.

See [benchmarks.md](benchmarks.md) for the separate single-run alpha results.

## Linux x86-64 GNU observations

Measured on Debian 13 x86-64 with the 0.1.0-alpha.1 portable-build
executables below. The standalone address-space ceiling was 128 MiB and
the per-job options were the defaults above. Every row had the exact
successful report count and ended with a fully released pool.

| Build / guest | Jobs | Wall time (ms) | Peak process RSS (KiB) | Fuel per job |
| --- | ---: | ---: | ---: | ---: |
| Default / main.py | 1 | 273.077 | 5,456 | 15,615,749 |
| Default / main.py | 2 | 285.207 | 8,400 | 15,615,749 |
| Default / main.py | 4 | 334.792 | 13,772 | 15,615,749 |
| Slim / hello.wasm | 1 | 2.111 | 2,416 | 70 |
| Slim / hello.wasm | 2 | 2.096 | 2,392 | 70 |
| Slim / hello.wasm | 4 | 2.632 | 2,708 | 70 |

| Input | SHA-256 |
| --- | --- |
| Default executable | `bd9c8c881e0822aee04d3762c3a2dd65a15b0151f08d34af527af5ec7b06611f` |
| Slim executable | `1c7112d7f90e031430de84eac2793d376faf34df3912fc93efa92997bbce1951` |
| `examples/python/main.py` | `177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5` |
| `examples/hello.wasm` | `a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5` |

The Python and Wasm rows use different workloads, so they do not show the
cost of the embedded interpreter on the same task. RSS and time can vary
between runs and are not necessarily monotonic for tiny jobs.
