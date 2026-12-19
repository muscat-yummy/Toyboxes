# Rust guest: departure headways

This source-checkout example reads one selected timetable and reports the gaps
between consecutive departures. It is not included in the ToyBoxes ZIPs.

The guest accepts 2 to 64 strictly increasing same-day times, one ASCII
`HH:MM` per row, with LF or CRLF and an optional final line ending. The input
must be at most 448 bytes. It has no operating-system or WASI imports; it reads
only the private `input` copy and logs one summary.

## Build and run

Use [Rust 1.90.0](https://blog.rust-lang.org/2025/09/18/Rust-1.90.0/) with
its matching [`wasm32-unknown-unknown` target component](https://doc.rust-lang.org/rustc/platform-support/wasm32-unknown-unknown.html),
and a trusted ToyBoxes CLI. On GNU/Linux x86-64, the
[matching Actions build](https://github.com/muscat-yummy/Toyboxes/actions/runs/50443015060/artifacts/17292045520)
contains both Default and Slim. Select and verify the GNU Slim inner ZIP
using its matching SHA-256 sidecar. The verified Slim inner ZIP has SHA-256
`ce379a673d1818b6c771dd953a18e1e2c4fa29858427ff8ef3817fefc06103b1`.
Actions artifacts are time-limited. This native CLI is separate from the
Wasm target and does not compile the guest. Compile `guest.rs` explicitly
for Wasm; it is not a Cargo host example. The commands below are for
GNU/Linux x86-64. Start in the checkout root and use a fresh local
working directory so that you do not change the source checkout or use an
existing pool.

The compiler line assumes rustup manages your toolchains. For a manually
installed Rust 1.90.0, use its matching `rustc` instead of `rustc +1.90.0`.
Set `TOYBOXES_BIN` below to the absolute path of the extracted `bin/toyboxes`.
Use a trusted, regular local input file.

```sh
(
    set -eu
    TOYBOXES_BIN='/absolute/path/to/bin/toyboxes'
    work=$(mktemp -d)
    trap 'rm -f "$work/headways.toybox" "$work/departures.txt" "$work/headways.wasm"; rmdir "$work"' 0
    cp examples/rust-headways/headways.toybox examples/rust-headways/departures.txt "$work/"
    rustc +1.90.0 examples/rust-headways/guest.rs --edition=2024 --crate-type=cdylib \
      --target wasm32-unknown-unknown -C panic=abort -C opt-level=s \
      -C codegen-units=1 -C link-arg=--no-entry -C link-arg=--export-memory \
      -C link-arg=-z -C link-arg=stack-size=8192 \
      -C link-arg=--initial-memory=65536 -C link-arg=--max-memory=65536 \
      -C link-arg=--strip-all -o "$work/headways.wasm"
    TOYBOXES_HOME="$work/pool" "$TOYBOXES_BIN" check-wasm "$work/headways.toybox" --json
    TOYBOXES_HOME="$work/pool" "$TOYBOXES_BIN" run "$work/headways.toybox" \
      --input-file "$work/departures.txt" --json
)
```

The reproduced Wasm is 4,646 bytes (SHA-256
`c1441c5b4c2703ba72e90fd3e4060f945f1be7e487ef43c52e134bdea51fab68`).
It imports only `toyboxes.read` and `toyboxes.log`, uses one fixed nonshared
64 KiB page, and exports `_start`, `memory`, and the immutable
`__heap_base` and `__data_end` globals.

The linked GNU/Linux x86-64 Slim build accepted the reproduced Wasm and
returned this report in `data[0].logs` using the bundled LF input (4,030 fuel):

```text
entries=4 min_headway_minutes=13 max_headway_minutes=23 gaps_over_20=2
```

An earlier GNU/Linux check accepted CRLF without a final line ending and rejected
descending times with `E_TRAP` and no guest log. These are functional checks,
not performance measurements.

This recipe is scoped to this dependency-free guest and the existing ToyBoxes
file-input interface. It does not establish support for arbitrary Rust crates,
WASI programs, or other host platforms.
