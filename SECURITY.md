# Security model

**Experimental SDK exception.** The [connected-io profile](docs/connected.md)
adds one explicit capability to a separate, non-serializable SDK job. The host
chooses and authenticates the peer and must supply a dedicated already-connected
socket. This capability can carry arbitrary application data in the authorized
directions. There is no protocol filter, protection against peer forwarding,
or quota on kernel queues, wire traffic and remote effects. Review the
[additional checks](docs/connected-review.md) separately.

**Alpha.** ToyBoxes isolates guest code inside a Wasm interpreter. It is not a
process boundary. Do not use it as the only boundary between mutually hostile
tenants, or when the host must survive arbitrary resource exhaustion. Review
[the verification record](docs/audit.md) before deploying it.

## What is trusted?

Trust the host application and callbacks, operating system, Rust dependencies
(including Wasmi), and the operator who selects manifests, files, runtime
overrides and capacity. Guest modules, Python scripts, guest bytes, logs and
error text are untrusted. A guest may disclose **anything** the operator gives
it. Guest input is not authorization to change the pool or load another file.

Keep these boundaries when embedding or deploying:

- Give the operator a private local directory. Protect all ancestors of
  `TOYBOXES_HOME`, guest entries and any `TOYBOXES_PYTHON` override against
  replacement. Managed configuration, including the explicit environment,
  and retained logs are plaintext. Do not place secrets there.
- Use one controlled pool per allocation domain. A missing home selects a
  stateless `run`; it does **not** share a budget with other invocations.
  Initialize and check your home first, or share a Rust `Session`.
  Use a local filesystem that supports exclusive file locks and atomic
  replacement for managed commands. Locking is for cooperating processes;
  there is no authentication between host users.
- Review files before starting a registration. `create` records a spec,
  not a signed copy of entry bytes. Never accept host path selections or
  manifests from a guest without a separate authorization layer.
- Treat output as data. JSON escapes control characters on the wire, but
  decoders restore them. Escape output for the destination, never execute
  logs, and do not assume that an error message is safe HTML.

## What is enforced?

| Area | Enforced in this version | Not guaranteed |
| --- | --- | --- |
| Execution | Validated Wasm with explicit imports, no automatic start section, interpreted execution. Python runs as another Wasm guest. | Native process isolation, VM fault containment or arbitrary CPython compatibility. |
| Permissions | Only the [guest ABI](docs/engine.md), explicit environment, optional private RAM files and bounded logs. No ambient WASI, host mounts, shell, resolver or guest IPC. TCP/UDP denied except for explicitly connected SDK jobs. | Secrecy of values granted to a guest, resistance to timing or resource side channels. |
| CPU | Finite lifetime fuel, bounded per-turn grants and prepaid host calls. Cancellation at scheduler boundaries. | Hard core percentages, wall-clock deadlines, global OS scheduling or metering of module translation, host callbacks and disk I/O. |
| Memory | Logical pool admission, caps on input/transfer sizes, linear-memory initialization and growth, tables, interpreter stack and file payloads. | Hard process RSS, allocator overhead, complete metering of parser/translator allocations, or host OOM recovery. |
| Storage | Private guest file bytes and count per invocation. Files disappear when the store is dropped. | Quota for host catalog, inputs, temporary state, reports or retained logs; durability through power loss. |

See [accounting rules](docs/isolation.md) for exact reservations. Unsupported
permissions must fail closed. Hosts needing strict CPU, memory, availability
or confidentiality boundaries should add independent process/OS isolation
or decline the workload. Keep headroom beyond logical reservations.

## Reporting and release policy

Use GitHub's **Report a vulnerability** option on the repository's Security
tab if enabled. Otherwise ask the maintainer for a private contact without
posting sensitive details publicly. Include the ToyBoxes revision, platform,
feature flags, expected policy and observed behavior. Remove secrets and
private data before sharing any logs or manifests.

Treat unintended host access, cross-guest disclosure, broken resource
admission, or silent permission fallback as release blockers. Add a focused
regression test and check both embedded-Python and Wasm-only builds before
resuming distribution. There is no independent certification or long-term
support branch for this alpha.
