# Detached PocketPy for Slim

The optional `ToyBoxes-PocketPy-2.2.1-pack1.zip` contains the same reviewed
370,569-byte PocketPy guest used by the standard build, its notices,
an inventory and two offline examples. It does not replace the
ordinary Slim executable. The operator verifies the pack, extracts
it into a new directory and supplies the absolute `TOYBOXES_PYTHON`
path for the invocation. See the [pack readme](python-pack-readme.md)
for POSIX and PowerShell commands.

There is no download/install hook, shim, new runtime setting or native
fallback. Slim without the value still refuses a Python job. The pack
provides the same [limited PocketPy compatibility](languages.md), not
CPython, pip, general sockets, TLS, asyncio or Discord compatibility.
The packaging format is maintainer metadata only; it is not another
ToyBoxes runtime and is not consumed by the loader. Declared capability
imports are not extra runtime permission. The usual per-job limits,
private VFS and default-denied network settings still apply.

## Produce the portable pack

From a trusted source checkout and with Python 3.11 or later:

```sh
python3 scripts/package-python-pack.py --output-dir /path/to/new/dist
```

This command needs no Rust, compiler, external packages or network.
It packages the pinned guest already checked into the repository,
rather than invoking its compiler. See the existing
[guest source and rebuild procedure](../runtimes/python/README.md)
to rebuild the Wasm from the two checksum-verified source/toolchain
archives. An intentional change to any release-pack content requires
a new pack revision, new checksums and another compatibility pass.

## Pack 1 verification record

The deterministic ZIP stores 19 regular files, including all ten
unchanged guest-linked notices and ToyBoxes' MIT license. It was
reproduced byte-for-byte using Linux Python 3.12.16 and 3.13.5 with
an empty inherited environment apart from the controlled locale, timezone and
PATH. It has no compression or runtime dependency on those Python
versions.

| Artifact | Exact identity |
| --- | --- |
| Pack ZIP, 413,999 bytes | `3efa5e0ca714d9299453b9ede10b28fa683a614fbfefa353cb375423914526bd` |
| Core Wasm guest, 370,569 bytes | `f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c` |
| Canonical pack checksums | `67e2156e95252aa27241a97cb31f3f508d8eb2f940a9b906918b99911c3c92bb` |

The source inventory and the pack inventory serve different purposes.
The former pins the reviewed guest, adapters and upstream notices in
the source tree. The latter seals precisely what is delivered in this
ZIP. Changing a readme or sample is treated as a new pack revision
rather than silently publishing different bytes under pack 1.

Reproduce the offline package-level check with:

```sh
python3 scripts/smoke-python-pack.py --pack /path/to/ToyBoxes-PocketPy-2.2.1-pack1.zip
```

On Linux, the same checker can accept the two known archived Slim ZIPs
via repeated `--slim-archive` options. It checks their pinned archive
and executable identities before running the samples **extracted from
the detached pack**, not the copies in the CLI archives. The archived
GNU x86-64 Slim contains executable SHA-256
`1c7112d7f90e031430de84eac2793d376faf34df3912fc93efa92997bbce1951`;
the static musl x86-64 Slim contains
`6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4`.

Both existing executables ran the bundled CSV report at 9 MiB logical
memory (37,955,789 fuel, identical three lines) and the private-file JSON
report at 32 MiB (15,560,953 fuel, `Above 34 : [37]`). The nonprivileged
Linux children had empty PATH and a 128 MiB per-process virtual
address-space ceiling. The test also confirmed that unset, relative
and missing guest paths are denied with `E_PYTHON_RUNTIME`, an ordinary
non-Python Wasm file with `E_IMPORT`, an insufficient configuration
with `E_CONFIG`, and an unsupported `asyncio` import with `E_TRAP`.
It does not verify native Windows/macOS, actual provider memory, general
Python compatibility or network use. The archived Slim executables
still run exactly as before when the pack is not selected.

A hosted CI push can produce a separate, temporary pack artifact after
checking offline reproducibility. It does not publish a GitHub Release
or enable the pack on any CLI; no archive transfer is needed for a
normal Slim startup.
