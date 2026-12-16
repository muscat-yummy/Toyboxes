# ToyBoxes

ToyBoxes runs WebAssembly guests and a subset of Python in a Rust interpreter
with explicit resource reservations. Use the `toyboxes` CLI or embed the same
runtime in a Rust application. It needs no daemon, administrator privileges,
containers, cgroups, namespaces, hardware virtualization or JIT.

**Alpha.** Guest code can use only the [ToyBoxes imports](docs/engine.md).
The CLI has no host shell, native guest binaries, WASI, host mounts or
network access. Fuel limits guest execution, and memory limits govern
guest allocations. Neither
is a kernel CPU quota or a hard cap on process RSS. Review [security and
host assumptions](SECURITY.md) before running untrusted inputs.

[日本語の使い方](docs/quickstart.ja.md) · [CLI and TOML](docs/cli.md) · [Rust SDK](docs/sdk.md)

**Experimental branch:** the [connected I/O SDK](docs/connected.md) can
accept a dedicated socket from a trusted Rust host. It is disabled by
default. No CLI command, manifest, or Python guest can turn it on.

## Install and run

[Install from a platform ZIP](docs/install.md) to run without Rust,
Cargo or host Python, when a matching binary archive is available. Choose
[static slim](docs/static-linux.md) on x86-64 Linux if the GNU build's
shared libraries are unavailable. It includes no Python guest.

From the root of a trusted source checkout or unpacked source archive
(the directory containing `Cargo.toml`), with Rust 1.90+ and Cargo:

```sh
cargo install --locked --path .
toyboxes run examples/hello.wasm
```

Expected output: `Hello, ToyBoxes!`. Cargo normally installs to `~/.cargo/bin`
(`%USERPROFILE%\.cargo\bin` on Windows). To skip installation,
run `cargo run --locked -- run examples/hello.wasm` in this repository.

For a host without a compiler, build with `cargo build --release --locked`
on a compatible machine. Copy `target/release/toyboxes` (`toyboxes.exe` on
Windows) and your guest files. Use a matching OS, architecture and system
library baseline. Only the build needs a Cargo registry or a prepared
dependency cache. A running ToyBoxes guest does not use cloud services.

```sh
toyboxes run examples/python/main.py --memory 64MiB
toyboxes run examples/hello.toybox --json
```

The default build embeds a PocketPy guest. See [Python compatibility](docs/languages.md)
for supported syntax and build options. There is no fallback to host
Python. Applications requiring pip, asyncio or sockets, including
`discord.py` bots, cannot run here.

## Share one pool

In a private working directory, run these commands once. The default
state directory is `.toyboxes`. To share a pool between directories, set
`TOYBOXES_HOME` to the same private, writable local path for each command.
Use a new or empty directory dedicated to this pool.

```sh
toyboxes check-config examples/hello.toybox
toyboxes init --memory 256MiB --cpu 0.5core
toyboxes create examples/hello.toybox
toyboxes start hello
toyboxes logs hello
toyboxes list
toyboxes stats --json
toyboxes remove hello
```

`create` registers the settings. `start` runs in the foreground and returns
when the guest finishes. To observe a live reservation, use `stats`
from another terminal during a longer run.
Pass multiple registered names to `start` to run a batch. To stop one,
issue `toyboxes stop NAME` in another terminal using the same pool.
No service is left running.

A minimal `hello.toybox` beside `hello.wasm`:

```toml
entry = "hello.wasm"
```

The manifest name defaults to its file stem. See the
[configuration schema](schema/toybox.schema.json) for keys and the
[CLI reference](docs/cli.md) for defaults, error codes and examples.

## Development

```sh
cargo test --locked --workspace
cargo doc --locked --no-deps
```

- [Architecture](docs/architecture.md), [execution engine](docs/engine.md), [resource accounting](docs/isolation.md), [language research](docs/languages.md)
- [Audit and platform status](docs/audit.md), [benchmark procedure and results](docs/benchmarks.md), [restricted-host acceptance](docs/hosting.md), [roadmap](ROADMAP.md)
- [Agent instructions](AGENTS.md), [llms.txt](llms.txt), [combined CLI and SDK guide](llms-full.txt)
- [MIT license](LICENSE) for ToyBoxes; [third-party licenses](THIRD_PARTY.md) apply to dependencies and bundled components.

The [initial alpha CI run](https://github.com/muscat-yummy/Toyboxes/actions/runs/49690377710)
passed on hosted Linux, Windows and macOS runners. The connected SDK has a
[separate verification record](docs/connected-review.md). A `128MiB` pool
alone is not evidence of operation on a 128 MiB host.
