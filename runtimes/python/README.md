# Reproducing the PocketPy guest

The default build embeds `pocketpy.wasm` (370,569 bytes). It can run offline;
neither Python nor the WASI SDK is required to use the CLI. The [compatibility
guide](../../docs/languages.md) describes the supported subset and limits.

## Verify the checked-in files

Run in this directory, from a trusted revision with LF line endings:

```sh
sha256sum --check SHA256SUMS
```

The checksum list covers the interpreter binary, adapter and build sources,
and license notices. It detects changes, not the origin of an untrusted
checkout. Review changes to the hashes themselves.

## Rebuild the guest only

The reference build uses Linux x86-64 and Python 3.12. Download the two
archives for a **maintainer** build, or supply cached copies for an offline
reproduction. The script checks both SHA-256 digests **before** extraction.

```sh
curl -fL https://codeload.github.com/pocketpy/pocketpy/tar.gz/refs/tags/v2.2.1 -o pk.tar.gz
curl -fL https://github.com/WebAssembly/wasi-sdk/releases/download/wasi-sdk-35/wasi-sdk-35.0-x86_64-linux.tar.gz -o sdk.tar.gz
python3 rebuild.py pk.tar.gz sdk.tar.gz
```

Prefer storing both archives outside the source tree. The script compares
the result byte for byte. Use `--out /tmp/candidate.wasm` to produce a
separate candidate for review. Upstream's unused line profiler can produce
compiler warnings about `clock`. The final module does not import a clock.
A clean second build matched the bundled file. This is not a claim of
reproducibility across compiler versions or build hosts.

`rebuild.py` removes module registrations and matching vector dispatch
cases from a temporary copy. It compiles the upstream C sources, including
the generated strings for in-memory Python modules. It adds ToyBoxes'
MIT-licensed `csv.py` to the same lazy loader; no CPython source is
copied. The OS, DLL and thread features are disabled. `deny.c` terminates guest exits and failed allocations
inside Wasm, and denies residual libc file and polling calls. `guest.c`
implements the [ToyBoxes ABI](../../docs/engine.md). Only five function
imports are present: `toyboxes.source`, `log`, `env`, `read` and `write`.
Exports: `memory` and `_start`. There is no WASI host, JIT or native Python
in this path.

After changing any input, review the diff, imports, licenses and current
hashes, then run `cargo test --locked --test language` with and without
`--no-default-features` from the project root. A guest upgrade may change
interpreter overhead and fuel consumption.

## Binary redistribution

Include the [notices](licenses/) with the guest or a binary embedding it,
along with ToyBoxes' own license and any relevant [Rust dependency
notices](../../THIRD_PARTY.md). The upstream library and support objects
retain their original terms:

| Source | Selected terms / notices |
| --- | --- |
| [PocketPy v2.2.1](https://github.com/pocketpy/pocketpy/tree/v2.2.1) | MIT; `PocketPy.txt`. Modified module selection as described above. |
| [Floating point conversion](https://github.com/pocketpy/pocketpy/blob/v2.2.1/src/common/floatconv.c), [math kernels](https://github.com/pocketpy/pocketpy/tree/v2.2.1/3rd/openlibm), [Zig-derived routines](https://github.com/pocketpy/pocketpy/blob/v2.2.1/src/common/dmath_zig.c) | Wuffs MIT option, OpenLibm individual permissive notices, Zig and musl MIT; `Wuffs.txt`, `OpenLibm.txt`, `Zig.txt`, `musl.txt`. |
| [wasi-libc](https://github.com/WebAssembly/wasi-libc/tree/1b72a152edb329d7b8400d03d5db85ede3dd13ac) | MIT option for wasi-libc, musl MIT and component notices, cloudlibc BSD-2-Clause, dlmalloc public-domain dedication. See `wasi-libc*.txt`, `musl.txt`, `cloudlibc.txt` and `dlmalloc.txt`. No host filesystem implementation is provided. |
| [compiler-rt](https://github.com/llvm/llvm-project/blob/5b10d2d74929eae78912771222c9855af97496f4/compiler-rt/LICENSE.TXT) | Apache-2.0 WITH LLVM-exception and accompanying upstream notices; `compiler-rt.txt`. |

The [WASI SDK 35 source tree](https://github.com/WebAssembly/wasi-sdk/tree/wasi-sdk-35/src)
pins the libc and compiler sources. SDK tools, operating-system packages,
upstream test suites and the other language VMs discussed in the guide are
not shipped as part of this interpreter.
