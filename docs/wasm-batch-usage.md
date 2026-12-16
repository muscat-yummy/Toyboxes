# Start independent managed jobs together

When registered jobs do not depend on each other and **all their
reservations fit at once**, pass all their names to one foreground
`start` instead of invoking `start` one by one. For example, with these
eight fixture names already registered in the same pool:

```sh
toyboxes start receipt-0 station-0 receipt-1 station-1 receipt-2 station-2 receipt-3 station-3 --json
```

This uses an existing command, not a new engine or a flag. One call
returns the separate reports together in JSON. Each guest still has its
own limits, fuel, state and private files. Don't use a batch to impose
an ordering between dependent jobs or force jobs past the pool capacity.
Batch admission and input preparation are all-or-nothing before guest
execution, so a bad input can prevent the whole batch from running.
With sequential starts, earlier jobs can finish before a later start
is refused. Guest completion order can differ even for healthy jobs.

## Observed speedup on the same executable

| Workflow | Median elapsed | p95 elapsed |
| --- | ---: | ---: |
| Eight sequential foreground `start` calls | 72.940 ms | 80.251 ms |
| One foreground `start` for the same eight jobs | 16.101 ms | 17.039 ms |

The single command was faster in **all 21 paired trials**. The
median of paired savings was **57.000 ms (77.93%)**; the two medians
and p95s in the table describe each arm separately. See the
[preregistered gate](../research/wasm-batch-usage/preregistration.md)
and [path-free raw receipt](../research/wasm-batch-usage/paired21.json).

Both arms used the same stock Slim (no embedded Python)
ToyBoxes CLI, four independent receipt jobs and four offline station
reports. The pool held 64 MiB logical memory, 16 KiB private
storage, and 2 logical CPU cores; each guest kept 8 MiB/250m, with
4 KiB private storage per receipt and none for station. The fuel
budget and capabilities were identical. Across 189 public `start`
commands and 336 reports, each name returned the same output and
fuel (327 per receipt, 828,332 per station). All timed starts
settled successfully before status checks, and exact stored logs,
unchanged limits and zero final reservations were verified.

The figures are elapsed for the complete foreground workflows,
including process setup, reporting and exit. The timed arms were
adjacent, alternated, on one nonroot Linux x86-64 host using tmpfs.
Each arm began with its own copy of one inactive catalog; clones
and verification were outside the clock. A single-threaded launcher
applied an external 128 MiB process address-space ceiling during
normal child startup. That ceiling and the duration are not
measurements of CPU use, resident memory, host-wide resources or
provider limits. There is no engine-stage attribution or guarantee
for other jobs or hosts. Batching can increase simultaneous resource
demand compared with running jobs in sequence.

## Reproduce the comparison

Use the exact stock runtime source [08d7479e](https://github.com/muscat-yummy/ToyBoxes/commit/08d7479e7906ebfe9cffbd76e66e4942b88de1ec)
and [the previous station recipe](wasm-phase-study.md#reproduce).
The driver verifies the binary and module pins, not just a version
number. It accepts only a new output file. Both setup and the test
use trusted local fixtures; no hosted jobs are launched.

```sh
python3 scripts/bench-wasm-batch-usage.py \
  --binary /path/to/pinned/toyboxes \
  --station-wasm /path/to/station-report.wasm \
  --output /new/paired21.json
```

- Slim CLI: 1,949,384 bytes, SHA-256
  `3a66f9a46e4c94d0ffb39d9d701ea8f133ac8641b27e8e1b4a0d3e093e4c3a34`.
- Station Wasm: 33,218 bytes, SHA-256
  `973e1ce37026ae372f97b85d60b995560db685a86189279e0fe102ffab39b5ab`.
- Receipt Wasm: 276 bytes, SHA-256
  `23fdc1bc97843caf42b86b9cd3ee9c26afbfc4168d99ff86a4acaa5d22a1b042`.
