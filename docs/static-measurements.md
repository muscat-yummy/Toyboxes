# GNU slim and static musl slim measurements

These are measurements of two exact Linux x86-64 Wasm-only executables.
Neither includes Python. They are from different build checkpoints, so
this is an artifact comparison, not a controlled test of the effect of
changing libc alone.

| Executable | Uncompressed bytes | SHA-256 |
| --- | ---: | --- |
| GNU slim, dynamically linked | 1,946,856 | `1c7112d7f90e031430de84eac2793d376faf34df3912fc93efa92997bbce1951` |
| musl slim, static PIE | 2,042,240 | `6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4` |

The host was Debian 13.7, Linux 6.18.64, x86-64. The benchmark ran
without root (UID 1000, no effective capabilities, no-new-privileges and
seccomp filter mode). The runner externally applied a **128 MiB virtual
address-space ceiling** to each timed process. Both executables ran with
no usable tools on their process PATH. No container root or hosting
provider was tested.

## Results

Wall time and CPU columns are medians in milliseconds. CPU is the measured
child user plus system time. RSS is the largest Linux `wait4` process
high-water among trials for that row. For a batch, these figures are for the
one CLI process handling the whole batch, not per guest.

| Workload | Trials per build | GNU wall ms | musl wall ms | GNU CPU ms | musl CPU ms | GNU peak RSS KiB | musl peak RSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Hello, one fresh CLI process | 20 | 1.987 | 1.320 | 1.111 | 0.479 | 2,528 | 1,824 |
| Receipt, one fresh CLI process | 5 | 1.973 | 1.253 | 0.983 | 0.496 | 2,508 | 1,824 |
| Counter, 1 managed job | 5 | 1,208.245 | 1,203.716 | 48.259 | 45.669 | 2,420 | 1,824 |
| Counter, 2 managed jobs | 5 | 1,208.010 | 1,204.747 | 89.554 | 81.552 | 2,452 | 1,824 |
| Counter, 4 managed jobs | 5 | 1,204.669 | 1,208.821 | 152.998 | 162.308 | 2,768 | 1,952 |

The hello median was lower for musl by about 0.67 ms; its 95th-percentile
wall time (19th sorted sample) was 1.839 ms versus 3.408 ms for GNU.
The receipt reads an explicit environment value, writes and reads a private
file, and logs `batch-042`. Hello, receipt and counter charged 70, 327 and
72,000,072 fuel per job, respectively, for both executables. Every
counter batch returned the named successful reports and released all
memory, storage and CPU reservations.

The static build removed the glibc loader dependency and had lower observed
RSS in these workloads. It was 95,384 bytes larger uncompressed.
Managed batch wall times were similar, and at four jobs the static build
used more median CPU in this sample. Choose the static archive when the GNU
loader is unavailable or incompatible; these runs do not establish a
general throughput advantage.

## Reproduce

Use the same executables and compare the same guest files:

| Guest | SHA-256 |
| --- | --- |
| `examples/hello.wasm` | `a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5` |
| `examples/receipt.wasm` | `23fdc1bc97843caf42b86b9cd3ee9c26afbfc4168d99ff86a4acaa5d22a1b042` |
| `examples/hosting/counter.wasm` | `647e9a5a647a5d4a3fd39a09eeeea06f210012780819f58f881f2af3d8ce1730` |

The optional Linux [RSS helper](../scripts/bench-rss.c) applies the
address-space ceiling to the child, not to the system. For the CPU
column, the same helper was built in a temporary directory with an
additional `fprintf` after `wait4`:

```c
fprintf(stderr, "cpu_us=%lld\n",
        (long long)usage.ru_utime.tv_sec * 1000000 + usage.ru_utime.tv_usec +
        (long long)usage.ru_stime.tv_sec * 1000000 + usage.ru_stime.tv_usec);
```

Use a fresh private, uninitialized `TOYBOXES_HOME` per direct run:

```sh
"$helper" "$binary" run examples/hello.wasm --memory 8MiB --storage 0B --cpu 0.25core --json
"$helper" "$binary" run examples/receipt.toybox --memory 8MiB --cpu 0.25core --json
```

For batches, use the [batch harness](bench-batch.md) with
`--guest examples/hosting/counter.wasm --memory-mib 8 --storage-kib 0`.
Each trial registers identical counter jobs with an 8 MiB logical memory
envelope, 250 millicores, and 100 million fuel. Time only the helper
invocation of `start NAME...`: initial registration and the final `stats`
check are outside the timed interval. The batch harness records wall time,
RSS and fuel. To retrieve CPU time as well, run the timed `start`
invocation through the helper directly and keep its `cpu_us` stderr line.
Alternate binary order between repetitions. Disk caches were not flushed.

The 128 MiB ceiling is a per-process virtual-memory limit, not a provider
whole-app limit or an RSS guarantee. The jobs use far less than their
logical memory grants; this is not a worst-case capacity test. Nominal
CPU shares, wall time and host CPU consumption are different measurements.
