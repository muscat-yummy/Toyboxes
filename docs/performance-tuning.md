# Performance choices for a constrained host

This guide is for the stock [consolidated alpha review](https://github.com/muscat-yummy/ToyBoxes/commit/d1953afbdf2e386953c74518c0b1833d3ce119a5).
Nothing here needs a new runtime, privilege or default. Use a trusted
[matching package](install.md) and private local pool. For the integrated
GNU/Linux Slim package use its [own review instructions](linux-gnu-review.md);
the benchmark and earlier archive receipts below are not new package tests.

| Your goal | First choice | When to leave it alone |
| --- | --- | --- |
| Finish several independent Wasm jobs sooner | Put their names in one `start` at their existing per-job limits, if the whole batch fits. | Run in sequence when quotas do not fit together, jobs depend on one another, or each result must be checked before the next start. |
| Reduce elapsed time of one Python report that needs multiple turns | Assign more of the **already free** CPU share to that one registration, if peers do not need it. | Keep the smaller share when other boxes need that capacity or the job already finishes in one scheduler turn. |
| Reduce actual CPU time for a sustained Wasm batch | If you build GNU x86-64 Slim yourself and can afford the footprint, evaluate the [separate O3 research build](#optional-source-build-not-the-default). | Use stock for tighter memory or size budgets, quick jobs, and other targets unless you have your own evidence. |

Choose the stock recipe that matches the workload and its free capacity.
Do not combine their speed figures. Increasing a job's reservation can
make the batch you wanted to run inadmissible. If neither stock recipe
fits, keep the current grants and make no acceleration claim.

## Check what fits before starting

Use `toyboxes stats --json` for pool capacity and active reservations, and
`toyboxes list --json` for each registration's saved limits and state.
Add the requested jobs' **full** memory, storage and CPU reservations to
the already active totals. All three sums must fit (as well as the
active-job count); a registered but inactive job does not reserve capacity.
Storage counts even with `filesystem = "none"` unless set to `"0B"`.
These commands show snapshots, not a reservation or admission preview;
other clients may use the free capacity first. They may also recover an
abandoned execution. `check-config --details` checks a manifest and entry
metadata, not its saved registration, guest contents or admission.

### Group independent Wasm jobs

Example: use the existing files in `examples/` and point `TOYBOXES_HOME`
to a **new disposable** private local directory. Verify the selected path
before `init`; do not initialize your normal pool for this example. The jobs request
72 MiB memory, 36 KiB storage and 375 millicores together; these
fit the illustrated 128 MiB / 64 KiB / 500m pool. Receipt's memory defaults
to 64 MiB, and hello still reserves its configured 32 KiB of storage.

```sh
toyboxes init --memory 128MiB --storage 64KiB --cpu 0.5core
toyboxes create examples/hello.toybox
toyboxes create examples/receipt.toybox
toyboxes start hello receipt --json
toyboxes stats --json
```

Instead of the grouped invocation, use `toyboxes start hello --json` then
`toyboxes start receipt --json` if they must run in sequence. A batch runs
in one foreground scheduler, not one OS thread per guest. Names, not
completion order, identify reports. Admission and preparation must both
succeed before any guest runs; one bad input can stop the whole batch.
Sequential starts can complete early jobs before a later failure. After
execution begins, one guest's trap need not stop its peers. Batching can
increase simultaneous occupancy compared with serial jobs.

This is the two-job workflow from [First managed batch](managed-quickstart.md),
not the timed fixture. In the separate [pinned eight-job Wasm proof](https://github.com/muscat-yummy/ToyBoxes/blob/183399f94b43de9153d90211c16bde2daa84ad49/docs/wasm-batch-usage.md),
64 MiB / 16 KiB / 2 cores fit all eight reservations. The same earlier
stock GNU/Linux Slim binary ran both arms: median elapsed **72.940 ms
sequential vs 16.101 ms batched**; 21/21 pairs favored batching. Output,
billed fuel by name, and settled state matched. This measured the full
foreground workflow, neither engine execution in isolation nor CPU or RSS.

### Give one Python job spare CPU capacity

Example: the [shipped report manifest](../examples/python/report.toybox)
defaults to `0.25core`. It reserves 32 MiB memory and 32 KiB storage; the
test used it alone in an already idle 64 MiB / 64 KiB / 1-core pool. To try
the larger request, copy that manifest next to its original `main.py`,
using a new filename. Replace its `name` with an unused one and add
`cpu` at the top level, before `[env]`. Keep the remaining fields,
including the original entry, lifetime fuel and permissions, unchanged.

```toml
name = "report-fast"
cpu = "1core"
```

```sh
toyboxes check-config examples/python/report-fast.toybox --details --json
toyboxes stats --json
toyboxes create examples/python/report-fast.toybox
toyboxes start report-fast --json
```

Use a reviewed [Python runtime](languages.md); the test used Slim with
the exact [detached PocketPy](python-pack.md) set by absolute
`TOYBOXES_PYTHON`, not system Python. `create` saves a settings snapshot
and an absolute entry path, not a copy of the program. Editing the old
manifest changes neither `start` nor `restart` for that registration.
A new name preserves the original row and log. If intentionally replacing
the old registration, first ensure it is inactive and save any wanted
logs: `remove` deletes the row and its log. You then have to create it
again; this replacement is not atomic. Keep the compared jobs in one pool
and run them separately. Separate pools do not share reservations.

The 1-core request takes all the CPU reservation of a 1-core pool while
its lease is held: it uses 750m more and leaves no room for a second
positive-CPU job. More CPU share changes [turn grants and pacing](engine.md#fuel-and-scheduling),
not OS priority or lifetime budget. In the [pinned Python proof](https://github.com/muscat-yummy/ToyBoxes/blob/37e3ee59abd765975dc44e4badba443c191183a4/research/pacing-usage/README.md),
same integrated GNU/Linux Slim binary and report, elapsed median went
from **291.9 to 94.8 ms** (67.8% median paired reduction, 21/21). Each
report used 15,560,953 fuel and produced the same output; paired CPU time
**increased by 1.012 ms** and paired peak RSS was unchanged. The short
hello control did not benefit. Do not raise the pool ceiling or the fuel
budget to apply this recipe.

## Optional source build, not the default

The [pinned GNU Slim O3 comparison](https://github.com/muscat-yummy/ToyBoxes/blob/ad459b64ba771679a91bd63de89262db9536027b/research/native-o3/README.md)
rebuilt the same integrated x86-64 GNU/Linux Slim source with Rust
`opt-level=3` instead of `s`, with the same toolchain, guest work and grants.
For four sustained Wasm jobs, paired median whole-process CPU fell **15.47%**
(7.795 ms, 28/31 wins), but median elapsed was about **94 ms in both**.
Paired peak RSS rose **268 KiB**; ELF size rose **12.64%** and ZIP size
**6.45%**. Tiny hello was not faster. This is a CPU-for-footprint tradeoff
for that source build, not a release, a change to the stock build, a
Python speed claim, or a result for Windows, macOS or static musl.

## Interpret results and refusals

- **Elapsed** is end-to-end wall time, including waits. **CPU time** counts
  time the process used the CPU, not skipped waits. **Peak RSS** is
  resident memory observed for the process. None is the configured
  logical memory, storage or CPU reservation. Fuel is billed guest work,
  not milliseconds or a hardware instruction count.
- The cited measurements are from nonroot x86-64 GNU/Linux. Their **128 MiB
  external per-process address-space limit** is not an RSS limit, an
  aggregate cap on several processes, or evidence for a 128 MiB hosting
  plan. More simultaneous reservations may cost memory on a restricted
  host even if the logical pool admits them.
- **`E_POOL`** means logical admission failed (capacity or active-job
  count). Check the blocking dimension and available share; choose a
  smaller batch, wait for capacity or keep the smaller request.
  **`E_BUSY`** is a conflict, not a speed signal. Check the named row and
  possible concurrent operations. Do not work around either by splitting
  the same host budget across unrelated pools.
- A named **preparation failure** (for example `E_IO` naming an input)
  means no guest in that batch ran. Correct the stated problem and retry
  explicitly; the others may not have been prepared. **`E_FUEL`** is a
  lifetime budget failure, not missing CPU share. A larger share does not
  fix it. **`E_MEMORY`** indicates an allocation or buffer failure, not
  proof of overcommit. See the [full error reference](cli.md#error-codes-and-troubleshooting).
