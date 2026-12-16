# Identify a configured pool ceiling

`E_POOL` remains the same machine-readable error code. The message now
identifies an exceeded configured logical memory, storage, CPU or
active-job limit when known. Memory and storage numbers are bytes; CPU numbers
are millicores of scheduling weight. These are reservations, not process
RSS, operating-system scheduler measurements or provider limits.

A pool can deny a new registration that cannot fit even on its own, or
a running batch if its combined reservation would exceed a ceiling. The
record singled out during aggregate checking is not necessarily the new
job, so the message does not attribute a prefix total or a particular
job's request. Use `toyboxes stats --json` for charged usage and configured
capacity, and wait for capacity or submit a smaller batch rather than
assuming a change to the host limit.

Three normal configuration cases verified with the exact managed
checkpoint had previously produced the same generic message:

| Binding configured limit | Valid job request |
| --- | --- |
| Memory 7 MiB, with CPU headroom | Memory 8 MiB |
| Storage 0 bytes, with memory and CPU headroom | 32 KiB private storage |
| CPU 1 millicore, with memory headroom | CPU 2 millicores |

The actual CLI test verifies each reported dimension and configured
ceiling, unchanged `{"ok":false,"error":{"code":"E_POOL","message":"…"}}`
shape, no registration, and zero additional reservations after refusal.
The SDK tests also cover overflow and the pool's active-job limit.
Parse the error code rather than the prose. There is no new limit,
enforcement path, fallback, external request or OS entitlement.

The matched unprivileged Linux release check used managed
`554b07fb5e9b1e7a0c26ee19ae5de00220c6fdd026e7d4b301d235c30679b4a3`
and the diagnostic candidate
`7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86`.
The candidate respectively reported **memory (7340032 bytes)**,
**storage (0 bytes)** and **CPU (1 millicore)**. Both refused all three
operations without mutating the catalog or charging resources. The
test observed a known configured ceiling, not real resource exhaustion.
