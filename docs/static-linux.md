# Static Linux portability probe

The portable archive workflow builds the GNU/Linux variant with glibc. A
separate experiment produced a static x86-64 Linux executable from this
source using Rust 1.100.1 and its official musl target. No C compiler or
system package was added for this build. The Wasm-only binary was
**2,042,240 bytes**, stripped. ELF inspection found neither `PT_INTERP`
nor `DT_NEEDED`. On the Debian 13 x86-64 development host it ran the
local Wasm greeting with no build tools on the process PATH.

This was a linker and launch test, not a release archive, an Alpine
kernel test, a tested minimum Linux version, or a provider test. The
target can help when the glibc loader or compatible system libraries are
missing. It still needs a suitable Linux kernel and permission to
execute. A musl archive should not be offered until its linked musl CRT
and Rust notices have been checked and both default and slim packages
have passed native acceptance on the intended hosts.

## Repeat the probe

On a Linux x86-64 build host with the official Rust toolchain:

```sh
rustup target add --toolchain stable x86_64-unknown-linux-musl
CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld \
  cargo +stable build --locked --release --no-default-features \
  --target x86_64-unknown-linux-musl

binary=target/x86_64-unknown-linux-musl/release/toyboxes
readelf --program-headers --dynamic "$binary"
test_home="$(mktemp -d)"
env -i TOYBOXES_HOME="$test_home/home" PATH=/not-a-tool-path \
  "$binary" run examples/hello.wasm --json
```

Verify that the ELF listing contains no interpreter or needed shared
library. Expect `Hello, ToyBoxes!` in the guest log and no runtime
download. Toolchain components and Cargo dependencies are build inputs
only. See [the native package workflow](../.github/workflows/ci.yml)
for supported artifact recipes; none currently emits a musl archive.
