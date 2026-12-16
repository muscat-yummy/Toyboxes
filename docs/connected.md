# Connected I/O: experimental Rust SDK capability

This is a separate experiment after the initial alpha. The `connected-io` Cargo
feature is **off by default**. Building it does not grant access to any guest.
Only `Session::run_connected` with an explicitly supplied endpoint links the
two extra functions. Normal `Session::run`, the CLI, managed registrations,
Python guests, and `TOYBOXES_PYTHON` overrides cannot request them. The
`.toybox` policy remains `network = "deny"`. See [test scope](connected-review.md).

## Host setup

The trusted operator provides one already-connected socket to each job.
ToyBoxes itself never chooses a peer, resolves a name, listens, connects,
reconnects or authenticates a transport. A capability is a single use of a
host-owned connection, not permission to create arbitrary connections.

```toml
[dependencies]
toyboxes = { path = "../Toyboxes", features = ["connected-io"] }
```

Run the [finite local example](../examples/connected.rs) from this checkout:

```sh
cargo run --locked --features connected-io --example connected
```

The example uses two loopback UDP sockets, a nine-byte send allowance, zero
receive allowance and one call. It checks the received payload, not just a
successful return code. There is no remote server. Do not embed an existing
production connection or credentials in a test.

To integrate a **dedicated** connection your own application has selected:

1. Use `net::Endpoint::tcp(stream, budget)` or `net::Endpoint::udp(socket, budget)`.
   Each constructor consumes the socket, validates budget and connected state,
   and sets nonblocking mode. An error is terminal. A connected UDP socket
   without a receive grant is send-only. Windows rejects UDP receive grants
   altogether: [Winsock documents a connected-socket restriction for recvfrom](https://learn.microsoft.com/en-us/windows/win32/api/winsock/nf-winsock-recvfrom).
   That restriction is not silently worked around with an unchecked read.
2. Construct `ConnectedJob::new(name, absolute_wasm_path, endpoint)`. It
   defaults to `Limits::default()` with storage set to zero, no environment
   or VFS capability, and the normal finite lifetime fuel. The fields
   `name`, `entry`, `env`, `fuel`, `limits` and `filesystem` are public. These
   jobs are explicit Wasm modules. They cannot import `toyboxes.source`.
3. Call `session.run_connected(vec![job], |name, fuel_used| false)`.
   This consumes the jobs. It reserves the entire batch using the same
   admission path as normal jobs; per-guest execution and cancellation use
   the ordinary [scheduler](engine.md). A rejected batch closes the handed-in
   sockets without running guest code. A guest that finishes, traps or is
   cancelled drops its endpoint with its store. Check each `Report.error`.

## Metered imports

The module exports `memory` and `_start` as usual. Both optional imports
use namespace `toyboxes` and signature `(i32, i32) -> i32`. Offsets and
lengths refer only to the guest's linear memory.

| Import | TCP | UDP |
| --- | --- | --- |
| `net_send(ptr, len)` | 1–4,096 bytes; may write fewer | 1–1,200 bytes, one datagram |
| `net_recv(ptr, cap)` | 1–4,096 bytes; may read fewer; 0 means EOF | 1,200–4,096 bytes of destination capacity. One datagram up to 1,200 bytes. A zero-length datagram returns 0. |

A nonnegative result is the number of application bytes transferred. Use
the correct offset for partial TCP transfers. UDP input is checked in a
private 1,201-byte buffer and must match the recorded peer. A datagram too
large for the protocol is discarded; partial payloads are not delivered.

| Result | Meaning |
| --- | --- |
| `-1` | Bad guest span, size or argument |
| `-4` | Calls or byte allowance exhausted, or request exceeds the remaining allowance |
| `-6` | Operation would block or was interrupted; no hidden retry |
| `-7` | I/O or peer verification error |
| `-8` | Oversize inbound UDP datagram |

`net::Budget` defaults to 65,536 bytes per direction and 64 total calls. The
maximum is 1 MiB **each** for `send_bytes` and `recv_bytes`, and 1,024 `calls`.
Zero denies that dimension. Before a syscall the entire request must fit,
even if a partial transfer might have succeeded. UDP receive requires 1,200
bytes of remaining allowance. Every admitted attempt consumes a call,
including `-6`. Successful operations debit actual transferred bytes; `-6`
does not debit bytes. Other failed attempts debit the full effective request.
Rejected arguments and insufficient quotas do not cause a syscall.
Even invalid or denied requests are charged fuel before dispatch:
`256 + ceil(clamp(requested_length, 0, 4096) / 4)`.

## Limits of this grant

- Give each job its own fresh connected handle, empty of previous-session
  data. No clones, aliases, concurrent reconfiguration or custom linger
  setting. [TCP handle duplication](https://doc.rust-lang.org/std/net/struct.TcpStream.html#method.try_clone)
  and [UDP handle duplication](https://doc.rust-lang.org/std/net/struct.UdpSocket.html#method.try_clone)
  can share the underlying socket. Rust ownership of one handle is not proof
  of exclusive access. The trusted host must uphold this contract.
- The guest can send arbitrary bytes to the selected peer, including any data
  it can read. A peer can relay data further; the runtime does not restrict
  application protocols, inspect forwarded destinations, provide TLS, or
  make an endpoint trustworthy. There is no guest resolver or automatic DNS.
  No raw descriptor is exposed to the guest. Avoid privileged proxy endpoints.
- Quotas exclude connection setup, OS queues, wire traffic, retransmissions
  and remote effects. Cancellation cannot retract already sent data. A
  nonblocking call is not a hard latency guarantee. A guest that immediately
  polls an empty socket spends calls and fuel. This is not an event loop.
- No capability is serialized, inherited by another box or retained across
  runs. Long-running protocols, pip, async networking and Discord clients
  are **not** supported by this experiment.
