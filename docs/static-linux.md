# Static slim for x86-64 Linux

Choose the static slim archive when a Linux x86-64 host cannot supply the
GNU build's glibc loader or compatible shared libraries. It is the
Wasm-first CLI without an embedded Python interpreter. macOS, Windows and
GNU Linux builds keep their [existing archive paths](install.md).

The Debian 13 x86-64 build and test used official Rust **1.100.1** and
its x86-64 musl sysroot. No C compiler or system package was added.
The stripped [verified executable](static-toolchain.md) is **2,042,240
bytes**. It has neither `PT_INTERP` nor `DT_NEEDED`, `RPATH` or
`RUNPATH`. This proves that the measured ELF does not require a loader
or shared library at startup. It does not establish support for every
kernel, Linux distribution, hosting sandbox or filesystem.

The [static archive workflow](../.github/workflows/ci.yml) builds only the
explicit slim variant for this target. This is a workflow artifact, not
a signed release. It uses the exact compiler commit and source notices,
and applies independent inspection and a restricted-process smoke test
before uploading a package. The [static CI job for the checkpoint](https://github.com/muscat-yummy/Toyboxes/actions/runs/49696172120)
passed on the hosted Linux runner. The [Alpine userspace review](alpine-review.md)
covers the exact ZIP tested in a separate musl-only rootfs. The
[host acceptance guide](static-host-acceptance.md) separates these results
from process ceilings and actual provider tests.

## Reproduce the local build and ZIP

Use a Linux x86-64 build machine with Rustup, Python 3.11+ and the
required notice files from the source checkout. Downloading the pinned
Rust components and Cargo crates is a build step, not a user runtime
dependency.

```sh
rustup toolchain install 1.100.1 --profile minimal --target x86_64-unknown-linux-musl
CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld \
  cargo +1.100.1 build --locked --release --no-default-features \
  --target x86_64-unknown-linux-musl

binary=target/x86_64-unknown-linux-musl/release/toyboxes
rust_notices="$(rustc +1.100.1 --print sysroot)/share/doc/rust/COPYRIGHT-library.html"
readelf --program-headers --dynamic "$binary"
python3 scripts/package.py --binary "$binary" --target x86_64-unknown-linux-musl \
  --variant slim --rust-notices "$rust_notices" --output-dir dist
setpriv --no-new-privs python3 scripts/smoke-package.py \
  dist/ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-musl-slim.zip \
  --python-runtime none --linux-as-mib 128 --exercise-stop
```

The package tool is for trusted builds. Inspecting an arbitrary ELF header
cannot authenticate the compiler or establish its linked libc. The exact
upstream notices, release identity and constrained smoke are part of the
build procedure, not authentication of a downloaded ZIP. Always verify
the origin and the matching sidecar before running an archive.
