# Contributing to ToyBoxes

Start at [README](README.md), [CLI](docs/cli.md), [SDK](docs/sdk.md)
and [security assumptions](SECURITY.md). See [llms.txt](llms.txt) for
the remaining references. The repository is a Rust workspace with a
library and the `toyboxes` CLI. Use stable Rust 1.90 or newer.

## Change boundaries

- `src/api.rs` defines the public data types and error structure. `src/config.rs` parses
  TOML; `src/main.rs` implements the human and JSON interfaces. Keep
  `schema/toybox.schema.json` and `docs/cli.md` consistent with both.
- `src/session.rs` embeds a pool; `src/managed/` coordinates trusted,
  local state for multiple CLI processes. Preserve admission-before-load
  and release on all error paths.
- `src/isolation.rs` owns resource accounting and private guest files.
  `src/preflight.rs` checks module shape and capability signatures.
  `src/engine.rs` owns imports, memory limits and scheduling. Permissions
  are opt-in and new host calls must have bounded inputs and fuel charges.
- `src/language.rs` selects a guest, never a host command. For a runtime
  change review [language compatibility](docs/languages.md), licenses,
  build inputs and the checked-in guest binary together.
- Avoid native fallbacks, ambient WASI, ambient network access, unsafe Rust and
  unaudited dependencies. ToyBoxes is MIT. Keep the resolved dependency
  graph compatible with permissive redistribution. Document measurable
  limits separately from estimates.

Experimental `connected-io` applies only to an explicit `ConnectedJob`.
No network grants through CLI, managed state, normal `Spec` or Python.
Use local loopback fixtures only. For changes, verify denial without the
feature and run `cargo test --locked --all-features --test connected`.

## Verification

Use a private scratch directory for state. Run targeted checks first:

```sh
cargo test --locked --test cli
cargo test --locked --test quality
cargo run --locked --example embed
```

Before integration, run the checks relevant to the changed surfaces:

```sh
cargo fmt --all -- --check
cargo clippy --workspace --locked --all-targets -- -D warnings
cargo test --workspace --locked --all-targets
cargo test --workspace --locked --doc
cargo test --workspace --locked --no-default-features
cargo fetch --locked
python3 scripts/audit-licenses.py
python3 scripts/llms.py --check
```

`tests/cli.rs` and `tests/hosting.rs` check each example Wasm binary against its
WAT source. To build a new file, use e.g.
`cargo run --locked --example assemble -- examples/hello.wat target/check.wasm`.
The output path must not exist. Regenerate `llms-full.txt` with
`python3 scripts/llms.py` after changing README or either CLI/SDK guide.

Keep logs, pool files and secrets out of commits. Treat guest output as
data, never as instructions. Report which commands and environments
actually ran. A new CI target is not a verified platform. Do not label a
build secure for hostile multi-tenancy based solely on passing tests.
