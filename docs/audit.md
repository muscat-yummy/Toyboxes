# Alpha verification record

This record describes the initial alpha tree. See [the connected SDK review](connected-review.md) for the later opt-in experiment.

This is an internal engineering review of ToyBoxes 0.1.0-alpha.1. It covers
the [documented boundary](../SECURITY.md), not penetration testing, a formal
proof, or certification for untrusted multi-tenant hosting. The checked-in
tests use local, self-contained fixtures. No live provider or service is
part of the tests.

## Checks and evidence

| Question | Source inspected | Evidence |
| --- | --- | --- |
| Can a failed batch consume a partial reservation? | `src/isolation.rs`, `src/managed/`, `src/session.rs` | [SDK integration tests](../tests/quality.rs) admit an exact-fit pair; lowering memory or storage by one byte or CPU by one millicore rejects the entire batch. A subsequent launch succeeds. Unit tests also cover checked arithmetic and load failures. |
| Does the decoder enforce the declared boundary? | `src/preflight.rs`, `src/engine.rs` | Checked declarations precede Wasmi validation. Tests reject unsupported imports, signatures, start sections and oversize initial dimensions. An ordinary Wasm growth refusal leaves memory usable. |
| Is CPU supply actually metered? | `src/engine.rs` | Finite countdown guests with two different weights receive different first-turn budgets. Cancellation releases both leases. A separate fuel-limited job ends with `E_FUEL` while a peer finishes. Host-call tests check charging before side effects and resumption exactly once. |
| Are guest data and permissions separated? | `src/config.rs`, `src/isolation.rs`, `src/engine.rs` | Both guests use the same key and private path with different values. Logs remain separate and a restart sees no prior file. Tests cover disabled files, quota-preserving replacement, no inherited environment, invalid paths, and rejected network grants. There is no socket, resolver, sharing or host-mount backend to enable. |
| Can the operator recover capacity? | `src/managed/catalog.rs`, `src/managed/mod.rs` | [Hosting test](../tests/hosting.rs) launches two CLI jobs in one pool, stops only one, observes the other's full lease, then terminates its own test child. The next observation reclaims capacity and the same group can start again. |
| Is there a native Python fallback? | `src/language.rs`, `runtimes/python/guest.c`, `runtimes/python/deny.c` | [Language tests](../tests/language.rs) exercise actual guest execution, private file exchange, unavailable host modules, explicit interpreter selection and bounded execution. The slim build rejects Python without an operator-supplied interpreter guest. |
| Do CLI and state match the contract? | `src/api.rs`, `src/main.rs`, `src/config.rs` | [CLI tests](../tests/cli.rs) check JSON envelopes, published Wasm examples against WAT sources, lifecycle, policy rejection, terminal control escaping and relative entries, including a Unix symlink case. |
| Are dependency terms accounted for? | Cargo manifests, lockfile, crate notices, guest notices | [Inventory](../THIRD_PARTY.md) includes build and test dependencies. The policy selects MIT where offered, preserves Unicode-3.0 and Zlib terms, and rejects unreviewed license expressions. [Guest notices](../runtimes/python/licenses/) and a SHA-256 manifest are separate. Checksums detect changes relative to a trusted checkout, not the author's identity. |

Two concrete review findings were corrected: an interrupted transient run
could lose its recovery marker before a catalog commit, and a rejected initial
allocation could be reported as an undifferentiated instantiation error.
Regression checks cover recovery after a second failed command and the
`E_MEMORY` outcome followed by a successful launch.

## Verification scope

On Linux the default build (Rust 1.100.1) and the Wasm-only build (Rust
1.90.0) each passed 41 checks, including 21
library tests, 8 CLI tests, 1 host lifecycle test, 4 language tests, 6 SDK
boundary tests and 1 doctest. The no-default-features language tests use an
explicit guest path where needed and also verify refusal without one.
The lockfile
inventory, guest checksums and generated reference checks passed.

- Linux x86-64: native execution and CLI measurements. See the
  [benchmark report](benchmarks.md) for the specific workloads and limits.
- [GitHub Actions run 49690377710](https://github.com/muscat-yummy/Toyboxes/actions/runs/49690377710)
  for the [initial alpha commit](https://github.com/muscat-yummy/Toyboxes/commit/ade2568bb434064490e955f6b29fc1665f11a269)
  passed on Ubuntu, Windows and macOS hosted runners. Each ran the native
  all-target tests and doctest and built the release profile. The separate
  review job passed. This evidence does not cover the later connected SDK,
  physical user devices, or installation on a bare host.
- Independent Rust 1.90.0 cross-target checks ran on Linux
  (`cargo check --workspace --locked --all-targets` for
  `x86_64-pc-windows-msvc`, `aarch64-apple-darwin` and
  `x86_64-unknown-linux-gnu`). These are type checks, not runtime results.
- Docker, Altare, a physical host with only 128 MiB available, network
  filesystems, 32-bit targets and constrained mobile operating systems were
  not tested. A per-process address-space experiment is not a whole-host test.

## Repeat the review

From the repository root, after fetching dependencies with `cargo fetch --locked`:

```sh
cargo test --workspace --locked --all-targets
cargo test --workspace --locked --doc
cargo test --workspace --locked --no-default-features
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
python3 scripts/audit-licenses.py
python3 scripts/llms.py --check
(cd runtimes/python && sha256sum --check SHA256SUMS)
```

For a focused run, `cargo test --locked --test quality` exercises the public
Rust API; `cargo test --locked --test hosting` checks cross-process leases.
Use Python 3.11+ for the inventory check. The checksum command uses Linux
`sha256sum`; it is not needed to run the CLI.

Recheck the affected boundaries after any engine, guest, permissions, limits
or locking change. Configuration validation and unit tests do not measure
total host memory or protect against interpreter defects. Keep the
[release blockers](../SECURITY.md#reporting-and-release-policy) in force.
