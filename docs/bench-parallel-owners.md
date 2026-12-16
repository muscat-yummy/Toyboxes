# One shared pool with several foreground owners

This Linux benchmark uses one pinned CLI, eight copies of the bundled
Python JSON job, eight dormant registrations, and an 80 MiB logical
pool. Every case uses a different fresh copy of the same seed catalog on
one local filesystem. The script splits the same eight names across
1, 2, 4 or 8 independent foreground commands sharing that pool. It does
not build an engine or compare different executable code.

```sh
python3 scripts/bench-parallel-owners.py \
  --binary /path/to/pinned/toyboxes \
  --rounds 16 --output parallel-owners.json
```

Use Python 3.11+ and the host's `/usr/bin/prlimit`. Only the harness
uses those tools. It runs as an ordinary user. Each CLI and control
process receives a 128 MiB address-space ceiling. This does not impose
a 128 MiB ceiling on the pool, all owners together or the whole host.

Wall time runs from launching the first owner to observing the last
exit, including coordination and launch overhead. Seed creation,
copying and postchecks are excluded. Rotating the case order reduces a
fixed order effect. The exact guest result, fuel, retained logs, dormant
state and zero remaining reservations must match. At least one observation
must see all eight names running in the shared catalog while every
foreground owner remains alive. That state does not mean all eight are
executing an instruction at the same instant.

## Interpret the memory observations

The unprivileged sampler reads only RSS and proportional set size
(PSS) totals from `/proc/<owned-child>/smaps_rollup` for its own live
processes. The measured PIDs remain owned until sampling ends. It
reports sample time windows, full-owner counts and discarded samples.
It does not try to increase privileges if memory information is
unavailable. A comparison summary leaves the memory result blank if
any trial in that topology lacks a full sample.

RSS includes shared resident pages in each process, so the sum may
count them more than once. PSS divides shared pages proportionally. The largest recorded sum is a non-atomic observation
of only the tracked owners, not their exact simultaneous peak or a
guaranteed bound. Sequential reads can combine slightly different
phases and miss transient peaks. Sampling itself adds observation
cost. This evidence does not establish provider limits or the overhead
of separately deployed pools.

## Local observation

Linux x86-64, 16 rotated trials per topology. CLI SHA-256:
`554b07fb5e9b1e7a0c26ee19ae5de00220c6fdd026e7d4b301d235c30679b4a3`. Fixture SHA-256:
`177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5`.

| Owners | Jobs per owner | Median wall (ms) | p95 wall (ms) | Median sampled max PSS (KiB) | Median sampled max RSS sum (KiB) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 8 | 288.699 | 342.310 | 14,015.0 | 14,628.0 |
| 2 | 4 | 286.603 | 303.275 | 15,688.0 | 18,846.0 |
| 4 | 2 | 291.236 | 358.938 | 18,942.5 | 27,192.0 |
| 8 | 1 | 298.150 | 331.968 | 25,530.5 | 44,002.0 |

All 64 trials observed eight concurrently running registrations and
verified the exact guest logs, fuel, dormant specs and final idle pool.
There were 13–14 complete memory samples per trial and one discarded
partial sample. One owner used the least sampled memory for these jobs
without a clear wall-time disadvantage. Eight owners increased the
reported PSS measure by about 82% relative to one owner. The summed
RSS comparison is larger because it counts shared pages more than once.
The p95 for 16 observations is the maximum observed time; it is
insufficient to characterize a latency tail.

## Independently check competing reservations and recovery

The memory measurements start only jobs that fit. A separate check
launches competing foreground owners into the same fresh local pool:

```sh
python3 scripts/check-parallel-owners.py \
  --binary /path/to/pinned/toyboxes \
  --sha256 554b07fb5e9b1e7a0c26ee19ae5de00220c6fdd026e7d4b301d235c30679b4a3 \
  --rounds-per-capacity 13 --output parallel-admission.json
```

Using finite counter fixtures on Linux x86-64, the 16 MiB test
admitted two of four candidates with CPU headroom; the 4-millicore
test admitted four of six with memory headroom. In 26 fresh homes,
all 52 capacity refusals reported `E_POOL` and all 26 duplicate
same-name requests reported `E_BUSY`. A selected stop refunded
exactly that job, while other children stayed live and charged; the
freed slot could then be reused. Interrupting one of the harness's own
foreground processes produced `interrupted` and likewise did not
terminate the other owners. Every trial returned to zero reservations
after cleanup. Different legal winners across repetitions are expected.

This check confirms per-child address-space limits, local file-lock
accounting and cooperative lifecycle behavior with this exact build.
It does not change the maximum concurrent reservations, test a real
provider or establish a whole-pool physical memory limit.
