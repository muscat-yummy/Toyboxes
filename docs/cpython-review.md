# CPython checkpoint: independent verification

[The measurement procedure](cpython-measurement.md) identifies the
release archives and build flags. The candidate is an unpatched local
CPython 3.14.2 cross-build from those inputs, not a published CPython
Wasm executable. The source SHA-256 matches the digest in Python.org's
adjacent Sigstore bundle; signature-chain verification was not performed.
The SDK 24 archive's filename and length match its official asset
listing. Its SHA-256 is an observed input pin. The Linux build used the
official WASI SDK 24 compiler with local flags
`--disable-test-modules --without-ensurepip 'CFLAGS=-O3 -g0'`.

| Candidate | Bytes | SHA-256 |
| --- | ---: | --- |
| Upstream-source local link | 7,715,699 | `0784f1e9c06452044d76dc77ff3bb97d0350a239489df02548b18edb7970c5f5` |
| Same link, stripped for analysis | 7,044,624 | `c73a7b035c0ad1d1a8f9d22e4d3129fd7e1899f18975a9b2c9c87d4004a41e13` |
| Bundled PocketPy control | 370,569 | `f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c` |

The raw measurement copy matched the cross-build file byte for byte.
The stripped copy retains 42 `wasi_snapshot_preview1` imports,
8,803 defined functions, 3,991,816 bytes of code-section payload after
its count, a 4,625-element initial table, and 40 MiB of declared initial
linear memory. These are static declarations, not working-set
measurements. The serial `libinstall` staging tree has 50,912,087 bytes
in 2,659 regular files; excluding `.pyc` leaves 13,864,268 bytes in
700 files. This is disk inventory, not a minimum library closure or
a measurement of loaded pages.

The same unchanged **GNU portable CLI** from source `820c208` ran
`print('boot')` with each interpreter selection in an empty-PATH
temporary directory. The bundled control exited 0 and printed `boot`
(13,760,329 fuel). Selecting either CPython file as the interpreter
exited 1 with `E_SIZE`, without stderr, a guest report or an initialized
pool. The first observed block is the existing **2,097,152-byte input
cap**. Later compatibility constraints are inferred from static shape
and policy, not measured startup failures. Neither CPython Wasm file
was started. No guard, quota or permission was relaxed.

A separate Linux repeat of the [CSV example](../examples/python/csv_report.py)
matched between native CPython and the bundled guest. Under a 128 MiB
process address-space ceiling the repeat observed peak RSS of 8,352 KiB
for **native** CPython and 5,436 KiB for ToyBoxes/PocketPy. This is not a
CPython-WASI result and does not establish fit on a 128 MiB host.
The checkpoint adds no CPython distribution, runtime dependency or
claim of complete CPython, socket, `pip`, or Discord compatibility.
