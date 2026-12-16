# ToyBoxes roadmap

This branch is an alpha for controlled local workloads. It is not a
production-isolation certification. A roadmap item is not a supported option.
Consult [the CLI](docs/cli.md), [security model](SECURITY.md) and
[verification matrix](docs/audit.md) for current behavior.

The [connected SDK branch](docs/connected.md) tests the first part of gate 2:
operator-supplied endpoints, not a network setting in ordinary manifests.
The following inventory describes the original alpha.

## Included in the alpha

- **Execution and scheduling:** Wasm32 preflight, interpreter validation,
  bounded memory/table growth, finite lifetime fuel, resumable turns, charged
  host calls and independent cancellation.
- **Pools and lifecycle:** admission before guest load, in-memory embedding,
  persistent local registrations, cross-process reservation locks and recovery.
- **Permissions:** private, temporary regular files; explicit environment;
  bounded logs. Host paths, network and cross-guest IPC are denied to guests.
- **Language:** an optional bundled PocketPy Wasm guest with a reproducible
  source recipe. This is a Python subset, not a drop-in CPython runtime.
- **Packaging:** Rust library and CLI, TOML manifests, JSON results, examples,
  automated tests, compatibility and licensing checks, and documentation.

## Acceptance gates for further work

1. **Provider and platform validation.** Run the [two-job acceptance
   procedure](docs/hosting.md) on dedicated restricted hosts. Record startup,
   peak whole-application memory, sustained CPU, explicit stop and abrupt
   restart. Extend the [initial alpha CI results](docs/audit.md) to the
   connected SDK on Windows, macOS and Linux. Test extracted [native CLI
   archives](docs/install.md) without build tools and evaluate the
   [static Linux slim artifact](docs/static-linux.md) using its
   [separate host acceptance](docs/static-host-acceptance.md).
   Type-checking is not execution.
2. **Explicit network capabilities.** Begin with operator-supplied connected
   endpoints, not arbitrary guest-selected hosts. Bound bytes, calls, socket
   buffers and pending work. Nonblocking I/O, cancellation and per-peer policy
   must be independently verified. Keep hostname resolution, DNS changes,
   TLS, UDP and inter-box channels separate decisions; do not enable ambient
   sockets to satisfy a compatibility test.
3. **Isolation and storage hardening.** Profile compilation resources and large
   concurrent batches, track memory retained outside stores, and minimize
   temporary copies. Evaluate optional durable private volumes with quota
   accounting, atomic writes and crash recovery. Keep direct host mounts
   disabled. A tighter deployment boundary may use optional OS controls,
   never prerequisites for the core.
4. **Further runtimes.** Compare additional language guests under identical
   limits. Validate imports and startup budgets before enabling shared,
   immutable runtime caches. Keep state private. CPython, package installation
   and asynchronous network clients require their own compatibility and
   resource tests. Follow the [Python acceptance gates](docs/python-acceptance.md).
   Passing a small Python script does not clear these gates.
5. **Lifecycle and release engineering.** Evaluate opt-in supervised restart
   with bounded retries, backoff and cancellation. Publish tested binaries
   with checksums and notices only after independent review, tested
   installation, and all relevant CI and license checks pass.

A release is blocked by any demonstrated isolation failure, silent permission
downgrade, quota accounting failure, incorrect license inventory or unsupported
feature advertised as working. A new host capability needs a written boundary,
explicit policy, resource accounting and negative tests before it is enabled.
