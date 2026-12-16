# Native Linux comparison of the two Static Slim artifacts

These results compare two exact x86-64 Linux musl Static Slim executables
under the same conditions. They run trusted local Wasm fixtures, with no
Python guest. Both binaries report version `0.1.0-alpha.1`; the hashes identify
the artifacts. The current one was built from
[the offline-report source](https://github.com/muscat-yummy/ToyBoxes/commit/b9566787e7917637cdf1dee2f3dd10147dcc1d87)
as described in the [static review](current-static-review.md). Several
source changes separate the builds. This is not a causal estimate of one
optimization or an update to the older archive.

| Artifact | Executable bytes | Executable SHA-256 | Inner ZIP SHA-256 |
|---|---:|---|---|
| Previous static Slim | 2,042,240 | `6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4` | `4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43` |
| Current static Slim | 2,044,768 | `308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405` | `2c521a0b440c5f66c1944d6a895b8e9d7c994fac8a09bf6fe8b2864e05b71813` |

## Results

Each row compares 21 adjacent old/current pairs, alternating which build
runs first and rotating case order. Values are medians. CPU is the timed
child's user plus system time; RSS is the median of its Linux `wait4`
peak RSS values, not per guest. The wall-time difference and win counts
compare the two executions from each pair, not the row medians.

| Workload | Wall ms, old → current | CPU ms, old → current | Peak RSS KiB, old → current | Paired wall difference, current − old | Current lower wall |
|---|---:|---:|---:|---:|---:|
| Direct hello | 1.489 → 1.458 | 0.536 → 0.476 | 1,696 → 1,864 | +0.015 ms | 10/21 |
| Managed, 1 job | 1.728 → 1.494 | 0.676 → 0.601 | 1,760 → 1,868 | −0.135 ms | 14/21 |
| Managed, 4 jobs | 2.219 → 1.887 | 1.113 → 0.953 | 1,888 → 2,016 | −0.340 ms | 13/21 |
| Managed, 8 jobs | 3.127 → 2.427 | 2.020 → 1.420 | 2,016 → 2,124 | −0.823 ms | 21/21 |
| Managed, 8 jobs + 56 inactive | 22.667 → 7.205 | 21.715 → 5.989 | 4,060 → 4,052 | −14.265 ms | 21/21 |

The dense 64-row case had 68% lower median elapsed time and 72% lower
median child CPU, with little change in peak process RSS. Its nearest-rank
p95 wall time was 51.082 → 11.766 ms. The 8-job case without inactive
registrations was faster in all 21 pairs too. Smaller workloads had
mixed paired outcomes: there was no consistent direct-start advantage,
and the small-case median process peaks rose by 108–168 KiB. The current
executable added 2,528 uncompressed bytes.

## Scope and reproduction

- The test host was Debian 13 x86-64, Linux 6.18.64, uid 1000, no effective
  capabilities, no-new-privileges on, seccomp filter mode. Scratch pools
  were on tmpfs. Child commands had an empty executable search path. The
  launcher applied a `128 MiB RLIMIT_AS` to each child; warm file caches were
  not flushed. This is not a provider memory limit or an RSS guarantee.
- Each active guest used the same `examples/hello.wasm` (SHA-256
  `a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5`),
  8 MiB logical memory, zero private storage, 250 millicores and 100,000
  lifetime fuel. The dense catalog was 692,884 bytes and had 56 idle
  registrations with four inert 3,000-byte environment values each. Each
  trial copied the same idle catalog and used a fresh process.
- All 210 timed commands passed. All 924 reports matched `Hello, ToyBoxes!`
  and 70 fuel per guest. Each managed run settled its exact expected
  records and logs with no pending files or logical reservations left.
  Each direct run left no managed pool behind. Version and state checks
  were outside the timed command interval.
- These figures do not measure heavy guest compute, worst-case memory,
  Python, repeated runs inside one process, scheduling fairness, disk
  latency, or performance in Alpine or on a provider. Alpine
  compatibility was checked separately with the exact packaged binaries.

Run the [paired comparison runner](../scripts/bench-current-static.py) from
a trusted checkout on Linux x86-64. Supply the exact two executables and
previous ZIP. The runner reuses the existing managed benchmark helpers
and builds the Linux `wait4` launcher outside measured intervals. Use a
fresh output pathname.

```sh
setpriv --no-new-privs python3 scripts/bench-current-static.py \
  --source . --old-archive "$old_archive" --old-executable "$old_binary" \
  --current-executable "$current_binary" --output "$new_json_path"
```

Raw 210-sample JSON SHA-256:
`a0338a5f4deb66539752d8635caaae3113d99f4427b7fc2d56e50cae1dbc91a3`.
