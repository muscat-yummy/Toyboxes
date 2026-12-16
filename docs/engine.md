# Execution engine

ToyBoxes uses [Wasmi 2.0.6](https://docs.rs/crate/wasmi/2.0.6) with
`stable`, `std`, `validate`, and `auto-dispatch`. It reads binary
WebAssembly, validates and translates it to internal interpreter bytecode,
and does not generate native machine code or require JIT permission. It
does not execute native binaries or provide a WASI system interface.

Each execution has its own Wasmi store, memory, linker, and host state.
ToyBoxes validates at most 2 MiB of module bytes per box and checks module
shape before translation. It ignores custom sections and enables Wasmi's
[strict parser and translator limits](https://docs.rs/wasmi/2.0.6/wasmi/struct.EnforcedLimits.html).
Translation is eager and finishes before scheduling. A Wasm start section is forbidden:
export a function named `_start` of type `() -> ()`. Imports require an
exported memory named `memory`. This configuration supports one wasm32
linear memory with 64 KiB pages, one table with at most 4,096 elements, a
256 KiB interpreter value stack, and up to 512 Wasm call frames. Shared
memory, multiple memories, memory64, custom page sizes, SIMD, and tail calls
are not supported. Admission also caps the code and data
sections at 1 MiB each, function bodies at 64 KiB, and local declarations
at 4,096 per function. See [the preflight implementation](../src/preflight.rs)
for all shape limits.

The store checks the initial memory allocation and any growth before
granting them. Denied initial memory and table allocation fail program
admission. Unavailable guest `memory.grow` or `table.grow` behaves as
specified by Wasm, returning `-1`. See [Isolation](isolation.md) for the
linear-memory budget calculation and the limits of logical pooling.

## Embedded Python code reuse

An admitted batch with multiple jobs using the compiled-in PocketPy interpreter
translates that exact bytecode once. Reuse does not apply to Wasm files,
`TOYBOXES_PYTHON` overrides, or connected SDK jobs. Even if a supplied file is
byte-for-byte identical to the embedded interpreter, it gets its own engine.
Nothing is retained to serve a later batch, on disk or in memory.

Each job is validated and preflighted independently, including its source
limit and initial linear-memory limit. It receives a fresh store, instance,
linker, memory, environment, private files, and log buffer. Stacks and fuel
are per execution. Preparing one job cannot run its `_start` before the rest
of the batch has been prepared.

The scoped preparation reference is dropped before scheduling. The last live
job using the shared code keeps it alive; its release does not depend on
later batches. Releasing an earlier job drops that job's own state and
returns its lease while the shared interpreter code remains available to
its peers. Logical reservations, CPU pacing, and limits are unchanged.
Reuse does not imply a hard RSS bound or grant capacity for extra jobs.

## Fuel and scheduling

A scheduler runs admitted guests in a single thread and visits ready guests
in queue order. After a turn that has not completed, the next grant is
eligible after at least 2 ms from its start. A grant adds 500 fuel per
configured millicore. At 250 millicores that is 125,000 fuel per grant,
nominally up to 62.5 million fuel per second after the initial grant.
Separate CLI invocations operate their own schedulers; their reservations
are accounted for together by the managed catalog.

In addition, the elapsed wall time of a turn (interpreter and capability
dispatch) sets a per-guest backoff:
`next_grant = turn_start + max(2 ms, elapsed × 1000 / millicores)`.
There is no missed-grant catch-up. While waiting, the scheduler
continues other guests and polls for stop requests with a 10 ms target.
An executing turn, a host callback, or OS scheduling can delay a poll. The backoff
can slow work even when its fuel budget would allow a faster grant.
It controls average cadence between grants; it does not limit the peak
CPU of the first or final turn and may count time spent descheduled.

A turn cannot spend more than its accumulated credit or the remaining
lifetime fuel. Wasmi's resumable fuel pause preserves the guest's stack
when the next billed operation needs more credit. Unspent credit carries
over up to 1,048,576 fuel. If a single operation requires more than the
turn ceiling or the entire remaining lifetime budget, the execution ends
with `E_QUANTUM` or `E_FUEL`, respectively. Split large bulk operations
into smaller chunks if a normal workload meets the turn ceiling.
`fuel_used` reports actual billed work, not allocated credit.

Fuel is Wasmi's internal cost unit plus the host-call charges below. It
is not a hardware instruction count, wall-clock timeout, throughput
guarantee, or a percentage limit on OS CPU usage. The engine cannot pause
in the middle of one billed operation. Validation, eager translation,
instantiation, initial data copies, reporting, and allocator overhead
are not covered by guest fuel. Stop requests are observed between turns,
not during compilation or a host call. This engine does not suspend
processes, checkpoint guest memory, or persist continuations.

## Guest ABI

Version: alpha. Module namespace: `toyboxes`. All arguments and return
values are Wasm `i32`. Addresses are unsigned wasm32 byte offsets;
lengths must be nonnegative. A successful import returns a byte count.
Names and paths are UTF-8. Log and file payloads are bytes; final log
reports replace invalid UTF-8 with U+FFFD.

| Import | Arguments | Behavior |
|---|---|---|
| `log` | `ptr, len` | Append bytes, up to 64 KiB total for this run. No partial append on failure. |
| `source` | `dst, cap` | Read the operator-selected script (up to 1 MiB). Python runtime guests only. |
| `env` | `key, key_len, dst, cap` | Read an explicitly configured value. No host environment inheritance. Key limit: 64 bytes. |
| `read` | `path, path_len, dst, cap` | Read one private file. Path limit: 255 bytes. |
| `write` | `path, path_len, src, len` | Create or replace one private file. Path limit: 255 bytes. |

For a read-style import, `dst = 0, cap = 0` queries the length without
a copy. Otherwise the destination range must be inside guest memory.
If the result does not fit, nothing is written. Transfers are capped
at 64 KiB per call except `source`. Private file permissions and path
rules are specified in [Isolation](isolation.md).

| Value | Meaning |
|---|---|
| `-1` | Invalid argument, range, or path. |
| `-2` | File or environment entry does not exist. |
| `-3` | Destination too small. |
| `-4` | Storage/log quota or host storage allocation failure. |
| `-5` | Private filesystem capability disabled. |

The linker accepts at most 32 imports and only the listed names and
signatures. Each import saves a typed request with scalar arguments;
the scheduler checks fuel before dispatching it. The charge is
`64 + ceil(bounded_request_bytes / 16)`; for file and environment calls,
the byte count includes the bounded path or key length. Invalid and
denied requests still pay a base charge. The runtime uses borrowed memory
for input. No external filesystem or network call is part of this baseline ABI.
Two extra charged imports are confined to [explicitly connected SDK jobs](connected.md).
Each successful dispatch resumes the Wasm continuation with exactly one
return value.

## Engine selection

| Candidate | Relevant behavior | Decision |
|---|---|---|
| Wasmi | Rust interpreter, selectable validation limits, resumable [fuel interruption](https://docs.rs/wasmi/2.0.6/wasmi/struct.TypedResumableCallOutOfFuel.html), explicit [typed host resumptions](https://docs.rs/wasmi/2.0.6/wasmi/struct.TypedResumableCallHostTrap.html). | Selected. |
| Wasmtime with Pulley | [Portable interpreter target](https://docs.wasmtime.dev/examples-pulley.html) rather than the usual native-code target. Async calls can yield at a [fuel interval](https://docs.wasmtime.dev/api/wasmtime/struct.Store.html#method.fuel_async_yield_interval); exhausting the global fuel traps. | Candidate if broader compatibility justifies its compiler/runtime dependencies. |
| WAMR | Offers a lightweight C interpreter. Its public [instruction-count limit](https://github.com/bytecodealliance/wasm-micro-runtime/blob/main/core/iwasm/include/wasm_export.h) terminates execution at the limit. | Not selected because the public counting API does not offer the same resumable turns and a Rust integration would need a C build and FFI. |

No cross-engine benchmark was performed for this selection. A WASM module
may behave differently under a different engine or Wasmi version. The
metering policy is not protection against flaws in Wasmi itself. Use a
separate process and appropriate host-level restrictions for adversarial
tenants, and see the project's support/verification status.
