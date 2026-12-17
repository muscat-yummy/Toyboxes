# A detached Python report under fixed Linux address-space ceilings

This checks the original Pack 1 private-file example on the exact static
musl x86-64 Slim package from
[Actions run 49983045533](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533).
It is a functional check, not a benchmark, minimum search, or change to
the runtime. The same official build was checked with Wasm in
[the archive comparison](../linux-slim-archives/README.md). Its hosted
static and pack steps did not run this exact Python pairing at these
ceilings.

| Select these exact inner ZIPs | SHA-256 |
| --- | --- |
| [x86-64 Linux static Slim](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533/artifacts/17083964028), 4,000,928 bytes | `80129282f4a311caddba34007481a64821481d039c57a97bb35e6ac2c6b05777` |
| [PocketPy 2.2.1 Pack 1](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533/artifacts/17083402548), 413,999 bytes | `3efa5e0ca714d9299453b9ede10b28fa683a614fbfefa353cb375423914526bd` |

These are separate optional CI artifacts, not a release or installer.
Actions downloads may require access and expire. Follow the
[ZIP integrity and extraction instructions](../../docs/install.md) and
[detached Pack 1 usage](../../docs/python-pack.md) in trusted new local
directories. Check the matching inner ZIP and sidecar; the Actions outer
wrapper has a different hash. See [pack provenance](provenance.json) and
[static archive provenance](../linux-slim-archives/provenance.json).
The CLI ELF is `8d501898f5fb3ce6b707c66a6d424d78b88f2db707e127d53623a152aebc63d7`;
the detached Wasm interpreter is
`f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c`.
A checksum does not authenticate an untrusted publisher.

## Use the same report

Use your verified absolute Slim executable and absolute Pack 1 directory.
Choose an **absent** path in a trusted private local working directory
for the example home; do not point it at your normal pool.

```sh
TOYBOXES_HOME=/absolute/private/lab/absent-home \
TOYBOXES_PYTHON=/absolute/verified/pack1/pocketpy.wasm \
  /absolute/verified/static-slim/bin/toyboxes \
  run /absolute/verified/pack1/examples/report.toybox --json
```

This is the ordinary invocation; it does not set any OS limits by
itself. For a bounded local check use the
[once-per-cap procedure](prereg.md) and [runner](check.py), not a search
over lower values. The original report reads the explicit manifest
value `LIMIT = "34"`, writes/reads a file in the guest's private RAM VFS
and returns `Above 34 : [37]` followed by LF. It does not create a file
named `report.json` in the host work directory. Keep the original
32 MiB logical memory, 32 KiB storage, private filesystem, denied network,
default 250m and lifetime 100,000,000 fuel. Slim does not use host Python
or fall back to it; the optional Pack must be explicitly selected.

## Result: exact report succeeded at all three tested ceilings

On one nonroot Linux 6.18.64 x86-64 test host, the verified pair ran the
same report once at each of these external per-process limits. Both
soft and hard `RLIMIT_AS` were set and read back just before exec.

| External address-space ceiling | Attempts | Result |
| --- | ---: | --- |
| 128 MiB (positive control) | 1 | Exit 0, exact output, 15,560,953 fuel |
| 64 MiB | 1 | Exit 0, exact output, 15,560,953 fuel |
| 32 MiB | 1 | Exit 0, exact output, 15,560,953 fuel |

Each emitted the same 100-byte JSON response, exactly the one report
with the expected LF-terminated log. All three had empty stderr, unchanged
sample inputs and no host report or pool directory. See the
[bounded, path-free receipt](receipt.jsonl) for the attempts, limit
readback, status, parsed fuel and stream hashes. Nothing else was
launched and no smaller ceiling was tried.

The result supports trying **these exact artifacts and this one report**
where the host permits normal executable use. It does **not** imply that
32 MiB is its minimum, that the process used 32 MiB of physical RAM,
or that it fits a 32 MiB container, whole-host budget or hosting plan.
Logical guest reservation and OS address-space limits are different
checks. We did not measure RSS, timing or parallel guests, validate a
different kernel/OS, or test CPython, pip, networking, Discord or a
provider.
