# Managed completion benchmark

Compare the pinned batch-engine baseline and a candidate with the same
release features and trust assumptions. Use the binaries from the paired
build, not a MiniWasm, static, or instrumented executable. This script
runs local, trusted binaries and the fixed bundled greeting fixture.

```sh
python3 scripts/bench-managed-completion.py \
  --baseline /path/to/pinned/toyboxes \
  --candidate /path/to/candidate/toyboxes \
  --rounds 21 --output completion-comparison.json
```

The host needs Python 3.11+ and a C compiler for the existing
`bench-rss.c` helper. ToyBoxes itself does not need either. Use a fresh
output file. By default it verifies and measures `small1`, `small4`,
`small8` and `dense8`; repeat `--case` to select cases. A same-binary
test or fewer than 21 pairs produces `smoke_only: true`.

The baseline CLI creates each template normally. The first three
templates contain only the scheduled registrations. The dense template
has eight scheduled and 56 dormant registrations; each dormant row has
four 3,000-byte synthetic environment values. No guest receives those
values. Templates stay idle. Every measurement starts a fresh CLI on a
copy of its template within the same scratch filesystem and gets its
own catalog, logs and lock file inodes.

Only the foreground `start` command wall time is timed. Seed registration,
reset, copying and postchecks are outside the interval; startup,
scheduling, completing the jobs and saving their logs are inside.
Run order alternates for each matched pair. Every measured process has
a 128 MiB address-space limit. Reports record wall time, child CPU and
peak RSS from Linux `wait4`, including each raw observation and median
and nearest-rank p95 summaries. A fresh process is not a cold OS cache.
These are not syscall traces or provider-wide memory measurements.

Each call must return the expected greeting and 70 fuel per job, store
the expected log files, leave zero used reservations, and preserve every
dormant spec and state and the catalog structure. An independent lifecycle
gate verifies selective stop and a fresh restart before the timing. If
measuring stop latency separately, record the request and acknowledgment
times alongside the first observation of the stopped state. The latter
includes polling granularity, CLI overhead and host scheduling. A stop
acknowledgment does not establish when the lease was released. No product flags or
guest permissions are added.

## Local result: group completion candidate

Linux x86-64, 21 alternating pairs per case. Every timed command and
both separate lifecycle gates passed. Changes below read baseline →
candidate. Timing covers complete commands and is not a syscall
breakdown.

| Executable | Bytes | SHA-256 |
| --- | ---: | --- |
| baseline | 2,317,640 | `9c2ab30371a35d066c3d8f4791ff84e50df40ae8ceef1c1f1fb63f4ca9334b48` |
| candidate | 2,319,736 | `554b07fb5e9b1e7a0c26ee19ae5de00220c6fdd026e7d4b301d235c30679b4a3` |

| Case | Catalog rows | Median wall (ms) | p95 wall (ms) | Median child CPU (ms) | Median peak RSS (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| small1 | 1 | 2.561 → 2.420 | 5.056 → 3.362 | 1.375 → 1.311 | 2,496 → 2,456 |
| small4 | 4 | 2.984 → 2.477 | 6.434 → 3.156 | 1.784 → 1.498 | 2,736 → 2,712 |
| small8 | 8 | 3.386 → 2.943 | 5.307 → 5.758 | 2.327 → 1.827 | 3,008 → 2,968 |
| dense8 | 64 | 16.359 → 7.079 | 21.822 → 18.829 | 15.223 → 5.823 | 5,420 → 4,900 |

The dense seed occupied 692,308 bytes. For that case the observed
median completion wall time fell 56.7% and median child CPU fell
61.7%. The small eight-row case had a lower median and an 8.5% higher
observed p95. No dormant environment or registration changed. These
observations concern local, equally brief guests finishing together;
selective stop and restart were checked separately.
