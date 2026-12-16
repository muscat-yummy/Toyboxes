# Static Linux toolchain and notices

This record covers the x86-64 Linux **slim** executable built for
`x86_64-unknown-linux-musl`. It does not cover every Rust target or future
release. ToyBoxes source is MIT; the executable includes third-party
code under its respective licenses. Static linkage does not change the
licenses of those components.

## Build record

| Field | Verified local build |
| --- | --- |
| Rust | 1.100.1, commit `20ddd01716a87c0fcf06ae4752d85a4abc15bcdf` |
| Rust LLVM | 23.1.5, Rust's [LLVM submodule at `0a5579e`](https://github.com/rust-lang/llvm-project/tree/0a5579eb649d3634a9c30ac873300cc2944fa070) |
| Host and target | x86-64 Linux GNU host, `x86_64-unknown-linux-musl` target |
| Linker and inputs | Rust-distributed `rust-lld`, the pinned Rustup musl target, and the locked Rust dependencies; no additional system C compiler or target C libraries installed |
| Executable | 2,042,240 bytes, SHA-256 `6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4` |

Use the procedure in [Static Linux](static-linux.md). The local stripped
ELF is a position-independent executable without a program interpreter or
declared shared dependencies. That is a property of this binary, not a
kernel or hosting-provider compatibility guarantee.

## Linked runtime components

Local link arguments and the linker map identify the toolchain inputs.
Rust's [self-contained target setup](https://github.com/rust-lang/rust/blob/1.100.1/src/bootstrap/src/core/build_steps/compile.rs#L344-L400)
also records how these files enter the target sysroot.

| Input | Provenance and notice |
| --- | --- |
| `libc.a`, `rcrt1.o`, `crti.o`, `crtn.o` | musl 1.2.5 with Rust release CI's upstream backports. Include the complete [musl COPYRIGHT](../toolchain-notices/musl-1.2.5-COPYRIGHT.txt), including file-specific notices. |
| `crtbeginS.o`, `crtendS.o` | LLVM compiler-rt from the pinned Rust LLVM checkout. Include its [license file](../toolchain-notices/llvm-compiler-rt-LICENSE.txt), which preserves the current license with LLVM exceptions and historical notices. |
| `libunwind.a` | LLVM libunwind from the pinned Rust LLVM checkout. Include its [license file](../toolchain-notices/llvm-libunwind-LICENSE.txt). GNU-compatible entry points do not imply that GCC's libgcc was linked. |
| `libcompiler_builtins-*.rlib` | Rust compiler builtins **0.1.160**. Its [manifest](https://github.com/rust-lang/rust/blob/1.100.1/library/compiler-builtins/compiler-builtins/Cargo.toml) declares combined terms. Include the [full builtins notice](../toolchain-notices/rust-compiler-builtins-LICENSE.txt). |
| Rust standard libraries and their bundled code | Preserve Rust 1.100.1's generated `COPYRIGHT-library.html` verbatim. The report includes entries beyond the code selected by this particular link. |
| Cargo dependencies | See [THIRD_PARTY.md](../THIRD_PARTY.md) and [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt). |

The linker executable itself is not embedded in ToyBoxes. The checked
link did not select a GCC libgcc archive or a glibc loader. The archive's
toolchain notices supplement the application and Cargo notices. If the
compiler version, sysroot, target, or native link inputs change, recheck
provenance and notices before distributing a new archive.

## Notice provenance

- The [musl 1.2.5 release announcement](https://www.openwall.com/lists/musl/2024/03/01/2)
  identifies the upstream archive. The upstream tarball was retrieved via
  the [Alpine source mirror](https://distfiles.alpinelinux.org/distfiles/v3.22/musl-1.2.5.tar.gz)
  and checked against the SHA-512 published by
  [Alpine's musl source recipe](https://github.com/alpinelinux/aports/blob/3.22-stable/main/musl/APKBUILD).
  The verified tarball SHA-256 is
  `a9a118bbe84d8764da0ea0d28b3ab3fae8477fc7e4085d90102b8596fc7c75e4`.
  Only `musl-1.2.5/COPYRIGHT` was copied into the repository; no Alpine
  build patches were used. This is a checksum verification, not a
  verification of the upstream OpenPGP signature.
- The actual libc used in the executable comes from the official Rustup
  target. Rust 1.100.1 identifies the x86-64 musl recipe in its
  [release image](https://github.com/rust-lang/rust/blob/1.100.1/src/ci/docker/host-x86_64/dist-x86_64-musl/Dockerfile)
  and [toolchain script](https://github.com/rust-lang/rust/blob/1.100.1/src/ci/docker/scripts/musl-toolchain.sh).
  That script pins musl-cross-make at `3635262e4524c991552789af6f36211a335a77b3`
  and applies the additional upstream patches carried in Rust release CI.
  The standalone musl notice is from the 1.2.5 base release.
- The two LLVM notices are exact copies of
  [compiler-rt](https://github.com/rust-lang/llvm-project/blob/0a5579eb649d3634a9c30ac873300cc2944fa070/compiler-rt/LICENSE.TXT)
  and [libunwind](https://github.com/rust-lang/llvm-project/blob/0a5579eb649d3634a9c30ac873300cc2944fa070/libunwind/LICENSE.TXT)
  from Rust's LLVM gitlink. The [builtins notice](https://github.com/rust-lang/rust/blob/1.100.1/library/compiler-builtins/LICENSE.txt)
  is from the Rust release source tree. The Rust library report comes from
  `$(rustc +1.100.1 --print sysroot)/share/doc/rust/COPYRIGHT-library.html`.

| Notice | SHA-256 |
| --- | --- |
| `musl-1.2.5-COPYRIGHT.txt` | `f9bc4423732350eb0b3f7ed7e91d530298476f8fec0c6c427a1c04ade22655af` |
| `llvm-compiler-rt-LICENSE.txt` | `1a8f1058753f1ba890de984e48f0242a3a5c29a6a8f2ed9fd813f36985387e8d` |
| `llvm-libunwind-LICENSE.txt` | `b5efebcaca80879234098e52d1725e6d9eb8fb96a19fce625d39184b705f7b6d` |
| `rust-compiler-builtins-LICENSE.txt` | `ab6eec6caf0fa5775e411c7a8bc6a45c4ef2956b0980b157ab74fc5cd62a928b` |
| Rust `COPYRIGHT-library.html` | `626556344c12679d7cab2c1aa2ce80de01937b62c2c88c62f0650a469be18799` |
