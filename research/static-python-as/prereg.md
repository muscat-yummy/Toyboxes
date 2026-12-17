# Static Slim + original PocketPy: fixed external memory compatibility checks

Freeze before any guest starts. This is ordinary functional acceptance of
one known report, not a timing or RSS experiment, an AS-minimum search, or
a new package. Historical pinned Slim + Pack 1 runs used previous ELFs
and AS128; the [matched archive QA](../linux-slim-archives/qa.json) for
this exact static ELF only exercised Wasm. No exact current pair baseline
or AS64/32 prior was found. Verify prior references without retesting them.

## Exact unchanged inputs and rights

- Same-run official native Linux x86-64 musl Slim artifact 17083964028,
  run 49983045533 exact source 9ccf4a2c2d19941fb60e67e926baffef5f2c81a8,
  verified wrapper and inner from the prior intake. 4,000,928-byte canonical
  ZIP 80129282f4a311caddba34007481a64821481d039c57a97bb35e6ac2c6b05777;
  2,052,352-byte static x86-64 ELF
  8d501898f5fb3ce6b707c66a6d424d78b88f2db707e127d53623a152aebc63d7.
  No ELF interpreter or shared-library dependencies; same existing binary,
  not a second kernel or proof of ability to execute at a provider.
- Same exact original Pack 1, artifact 17083402548 from that run,
  canonical ZIP 413,999 bytes and SHA-256
  3efa5e0ca714d9299453b9ede10b28fa683a614fbfefa353cb375423914526bd.
  Original reviewed 370,569-byte guest
  f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c,
  passed explicitly via absolute `TOYBOXES_PYTHON`. Validate wrapper and
  canonical inner checksums, inventory, and that exact pack report and
  guest were selected. Stop on discrepancy or inaccessible bytes; no rebuild,
  surrogate archive, substituted guest or system Python fallback.
- Actual extracted Pack 1 `examples/report.toybox`
  6709e1d946ed0c1ee87b11cb352e6525889573d60221b7c0826defba76ba61d9
  and `main.py`
  177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5.
  Same signed integer example reading LIMIT=34, selecting the sole 37, and
  writing/reading `report.json` only within the guest's private RAM
  filesystem. Keep logical 32 MiB memory, 32 KiB private storage,
  default 250m and 100,000,000 fuel, `network = "deny"` as before.
  No cap escalation, alternate privileges, Python code or CLI flags.
  `toyboxes run report.toybox --json` with original copied filenames
  and an absent private home; no managed catalog, no host output file.

## Fixed tests, no replay

One nonroot x86-64 Linux test host, closed stdin/empty PATH/clean explicit
env, fresh private scratch per call and unchanged pinned executable/pack/
fixtures. Set hard and soft Linux **RLIMIT_AS** per launched process,
before exec. Use exactly **128, then 64, then 32 MiB**, each once at most.
The 128 call is an exact-pair positive anchor, not a new performance
baseline. Each next smaller call is conditional on the previous exact
success. Stop on any non-success, preserve evidence, do not infer lower
caps from it. No warmups, extra hello, retries or more candidate ceilings.

Success requires exit 0, no stderr, exact JSON success envelope with
one named report, log `Above 34 : [37]\n` (literal LF), billed fuel
15,560,953 and no error. Check unchanged selected inputs and fresh
absent pool and no new host output in the owned scratch. For a refusal,
retain actual exit/signal, parsed allowlisted legacy E_* status and bounded
report indicators even if a terminal failed report is returned; require
no successful report or private data exposed from the report, and inspect
scratch for partial output/state. Do not assume the source of an OS,
launcher or guest failure from exit alone.

For each attempt, fsync a path-free launch record and after the child,
before any gate assertions, a capped parsed disposition with ordinary
error code/bounded numeric fuel where available, state/side-effect status,
raw stream lengths and digests. Record deadline/output-limit/launcher
errors separately. Only kill an owned subprocess group if the bounded
runner needs to stop it. Skip RSS/time observations in this compatibility
study. Report **only exact success at the tested ceilings** on the one
Linux kernel/host; do not present the lowest positive cap as a minimum,
RSS or whole-process-guaranteed workload budget, shared-host limit,
other OS/CPU/guest support, CPython/pip/network/Discord or provider proof.
