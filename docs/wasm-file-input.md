# Summarize an explicit sensor file with Wasm

The [WAT guest](../examples/sensor-summary.wat) reads six signed 16-bit
measurements in little-endian order, in tenths of a degree Celsius. It reports
the minimum, maximum, sum and number warmer than −18.0 °C. It rejects input
that is not exactly 12 bytes or contains a value outside −50.0 to 25.0 °C.
It uses only the existing `toyboxes.read` and `toyboxes.log` Wasm imports.

From a trusted source checkout, build the CLI and use the in-repo assembler.
The examples below use a POSIX shell and a private, trusted local directory.
Use a matching build with [the platform's local-file restrictions](cli.md#give-a-one-shot-wasm-or-python-guest-one-local-file).
The WAT and manifest are source examples; no compiled guest is shipped here.

```sh
cargo build --locked --bin toyboxes
work=$(mktemp -d)
cp examples/sensor-summary.toybox "$work/sensor-summary.toybox"
cargo run --locked --example assemble -- examples/sensor-summary.wat "$work/sensor-summary.wasm"
printf '\070\377\075\377\121\377\140\377\113\377\112\377' > "$work/readings-a.bin"
printf '\070\377\075\377\121\377\140\377\113\377\126\377' > "$work/readings-b.bin"
TOYBOXES_HOME="$work/unused-pool" ./target/debug/toyboxes run "$work/sensor-summary.toybox" --input-file "$work/readings-a.bin"
TOYBOXES_HOME="$work/unused-pool" ./target/debug/toyboxes run "$work/sensor-summary.toybox" --input-file "$work/readings-b.bin"
```

Expected output, one line per invocation:

```text
samples=6 warm=2 min=-200 max=-160 sum=-1093
samples=6 warm=3 min=-200 max=-160 sum=-1081
```

The manifest reserves 8 MiB of logical memory, 4 KiB of private storage and
250 millicores. It denies network access and does not restart. Each run
copies only its selected file into the guest-private `input` file. The host
files are unchanged, and the guest copies disappear on exit. Leave
`unused-pool` absent; an existing pool is refused. It does not require a
Python runtime and is not WASI, a host filesystem mount or standard input.
