# Connected I/O experiment: verification

Scope: the **optional Rust SDK feature** `connected-io`, disabled by
default. This is an engineering review and a loopback conformance check,
not a third-party audit or a claim of safe multi-tenant deployment.
See [the feature contract](connected.md).

## Review

| Boundary | Check |
| --- | --- |
| Explicit grant | `Session::run_connected` consumes one host-selected socket per job. Ordinary `Session::run`, managed jobs, CLI jobs, and Python jobs keep the ordinary import profiles. Cargo flags do not grant a socket. Both structural preflight and Wasmi linking enforce the profile. |
| No routing authority | A guest supplies data and buffer lengths, not addresses. Endpoint construction requires a connected host socket. The ABI has no DNS, bind, listen, connect, retarget, or socket-option operations. |
| Bounded calls | The scheduler charges fuel before dispatch. Each authorized call makes at most one nonblocking I/O attempt after checking its byte and call budgets. An empty receive can return retry but still consumes a call. The host does not retry on the guest's behalf. |
| Separate state and cleanup | The endpoint and its quotas live in the job's store. A different job cannot select the endpoint. A cancelled job or failed batch drops the dedicated connections and releases leases. |
| UDP source identity | Non-Windows receives use a private 1,201-byte buffer and compare the sender's address, port and, for IPv6, scope ID with the pinned peer before copying. Oversized data is not delivered partially. This is local source filtering, not peer authentication. |
| Windows restriction | The constructor rejects UDP receive grants on Windows. The Windows `recvfrom` documentation lists `WSAEISCONN` for connected sockets; the implementation does not fall back to a call that cannot check the sender. Windows UDP is send-only and requires `recv_bytes: 0`. TCP uses the stream interface. |

[Microsoft's `recvfrom` documentation](https://learn.microsoft.com/en-us/windows/win32/api/winsock/nf-winsock-recvfrom)
is the basis for the conservative Windows restriction, not a native
compatibility test. No new Rust dependencies are introduced.

## Observed results

Linux x86-64, IPv4 loopback using test-owned sockets and ephemeral ports:

- **9/9** SDK and CLI integration checks with the feature enabled.
  TCP round trips and both byte budgets; UDP payload bounds and datagram
  boundaries; call exhaustion after a would-block result; two separate
  peers; cancellation; failed-batch cleanup; rejection without a UDP peer;
  and preserved default-deny behavior.
- **2/2** tests without the feature. The same cases also passed with the
  feature on: an ordinary Wasm job cannot import networking, and an
  explicitly supplied Wasm interpreter for a Python job cannot acquire
  a network import. Neither case connects to anything.
- Across the workspace, **57** checks passed with all features, including
  the doctest. A separate address-comparison test passed for the IPv4 and
  IPv6 address, port and scope rules, without exercising an IPv6 route.
  The SDK demo delivered exactly nine bytes. The nine integration checks
  also passed with `connected-io` but without embedded Python.
- Rust **1.90.0** cross-target `cargo check` passed for x86-64 Linux,
  x86-64 MSVC Windows and Apple Silicon macOS. This checks code and test
  types only.
- On the [reviewed experiment commit](https://github.com/muscat-yummy/Toyboxes/commit/7ed129171d432865af7839b372d71ecef2302538),
  [GitHub Actions run 49691441260](https://github.com/muscat-yummy/Toyboxes/actions/runs/49691441260)
  passed the connected integration and endpoint unit tests on Ubuntu,
  macOS and Windows hosted runners. Windows exercised send-only UDP
  and rejected receive grants. These runs used loopback, not physical
  user devices, a provider, IPv6 routes or this later archive workflow.

Repeat from the worktree:

```sh
cargo test --workspace --locked --all-features --all-targets
cargo test --workspace --locked --all-features --doc
cargo test --locked --no-default-features --test connected --features connected-io
cargo test --locked --test connected
cargo +1.90.0 check --locked --workspace --all-targets --features connected-io
```

## Limits and release checks

The embedder must hand over a dedicated connection with no live alias,
reconfiguration, or linger option. The runtime cannot establish that
precondition from an owned Rust socket handle. Application authorization,
TLS, service authentication, routing, DNS and endpoint setup remain
outside the runtime. A guest can send arbitrary bytes to the granted
peer, and that peer may forward them or act on them. Do not grant
connections carrying more authority than the guest should have.

Quota counts govern guest buffers and attempted I/O; they do not cap
kernel socket memory, incoming transport bytes, retransmissions, remote
processing, wall-clock delay or process RSS. The OS and interpreter
remain trusted. Treat all inbound bytes as untrusted. The experiment does
not enable sockets for CPython, PocketPy, TOML, CLI or native programs.

Before promoting this experiment, exercise IPv6 and review the intended
operator contract. No external service, Altare host, IPv6 route, adverse
network conditions, or kernel-resource measurement was included in this
review.
