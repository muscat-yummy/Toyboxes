# ToyBoxes architecture

A box is a fresh interpreter instance, a finite execution budget and a small set
of capabilities. It is **not** an OS user, an OCI container or a host process.
The host accepts WebAssembly binary modules and a Python subset compiled and
interpreted inside a pinned WebAssembly guest. Neither path launches a native
guest runtime. See [security assumptions](../SECURITY.md).

## Decisions

**Rust with an interpreter.** The core, SDK and CLI are one Cargo package in a
workspace. They share one execution path, have no daemon dependency, and forbid
unsafe Rust in first-party host code. Dependencies and guest implementations
remain separate trust decisions. See [the inventory](../THIRD_PARTY.md).

[Wasmi's resumable fuel exhaustion](https://docs.rs/wasmi/latest/wasmi/struct.TypedResumableCallOutOfFuel.html)
and resumable host calls permit a synchronous scheduler without a native
compiler, async executor or a thread per box. We pin the exact release because
both feature coverage and fuel behavior matter. [The engine comparison](engine.md#engine-selection)
explains the alternatives, including Wasmtime with Pulley and WAMR.
Native processes, container and VM backends need host controls that may not
exist on the target deployment. Where required, use them as an additional
boundary; they are not a fallback for unsupported guest features.
[Language research](languages.md) covers why the Python adapter is a Wasm guest,
not native Python with selected builtins removed.

**No ambient system interface.** A module can request only the
[ToyBoxes ABI](engine.md). This follows the distinction between
[link-time capabilities and runtime handles](https://raw.githubusercontent.com/WebAssembly/WASI/main/docs/Capabilities.md);
ToyBoxes does not link WASI. Unrecognized grants, malformed manifests and
unexpected imports fail closed. Ordinary sessions, Python and managed commands deny networking. The experimental
[connected SDK](connected.md) requires a separate job type and a dedicated endpoint
from a trusted embedder. No guest gets authority to choose peers or create sockets.

## From command to completion

1. `config` accepts an operator-owned file path or decodes strict TOML into
   `Spec`. `Spec::validate` checks identifiers, paths and the resource envelope.
   Limits use integer bytes and millicores. A name is not a host path.
2. `Managed` or `Session` reserves every requested allocation before reading
   guest files. A registration is configuration only; it consumes no execution
   slot until start. A batch load failure runs **none** of its guests.
3. `language` reads bounded module/source buffers. An explicitly selected Python
   pack is also a Wasm module; invalid overrides cannot select native Python or
   silently fall back to the embedded guest.
4. `preflight` restricts the shape of input before eager interpreter translation.
   Full Wasmi validation and the store limiter remain required. Each machine
   owns its Store, private memory, table, environment, raw log and VFS.
   An admitted batch can reuse only the exact embedded Python code as
   [described here](engine.md#embedded-python-code-reuse).
   Guest code cannot run via a start section during admission.
5. `engine` schedules eligible guests in one foreground thread per batch.
   Fuel is supplied in bounded turns. Host imports suspend before side effects,
   accrue a separate cost against the same lifetime budget, and resume with an
   integer result. Each report belongs to a sandbox name; completion order is
   not request order. A runtime trap, fuel exhaustion or cancellation affects
   that guest, not a successful peer.
6. The scheduler drops a guest's continuation and Store before notifying
   its owner. An SDK session returns that lease immediately. Managed
   execution settles already-finished guests in one catalog transaction
   at the end of the current queue pass, without waiting for another pass.
   A retained `Report` is host data, not a live sandbox. A later run
   starts with a fresh VFS and empty memory apart from module initializers.

See [isolation and accounting](isolation.md) for numeric limits, [CLI](cli.md)
for state/error names and [Rust SDK](sdk.md) for embedding.

## Scope of shared capacity

- **`Session`** holds one in-memory pool. It requires no writable state
  directory. Each call to `run` can schedule a batch and has a trusted
  cancellation callback. Sharing the same session shares capacity; separate
  sessions do not discover each other. Admission is serialized only while
  reserving the batch. A failed reservation, load error or unwind drops
  owned leases.
- **`Managed`** coordinates all cooperating clients using the same local home.
  A one-shot `run` made with a nonexistent home uses an independent stateless
  session. If a home exists but is broken, inaccessible or uninitialized,
  `run` fails instead of ignoring it. Initialize first and set a consistent
  `TOYBOXES_HOME` when a shared cap is required.
- Parallel CLI invocations use separate threads in separate processes and
  independently paced schedulers. They share admission accounting, not a
  global ready queue, OS CPU entitlement or host-wide memory cap.

## Local state protocol

Use a dedicated, empty, trusted directory on a filesystem with reliable local
locks and replacement by rename. A fresh home is created with mode 0700 on
Unix, subject to umask. Unix homes writable by group or others are rejected.
On Windows place the directory under appropriate user ACLs. Keep the directory
and its parents under operator control. Symlink metadata checks are not a
defense against a host principal racing filesystem changes.

- `pool.lock` is a stable [file lock](https://doc.rust-lang.org/std/fs/struct.File.html#method.try_lock)
  protecting short catalog transactions. No guest runs under it. `pool.json`
  is versioned and replaced from an adjacent, synced temporary file. The
  catalog contains settings, **including environment values in plaintext**;
  `list` never returns their contents. A registration snapshots configuration,
  not the entry's bytes. Start reopens the registered operator-controlled file.
- An active registration holds an OS lock on a separate per-name lease file
  across loading and scheduling. Names are hex-encoded to avoid path and
  case-folding ambiguity. Under the catalog lock, a reader can acquire a
  formerly live lease only after its owner releases it or exits. It then marks
  an abandoned registration `interrupted`, or forgets an abandoned transient
  run. Lock errors are not evidence that a job died. A stop request is a
  per-job signal checked between turns, not an OS signal sent to a PID.
  A stop request is not a completion acknowledgment. Finished managed
  rows become visible after the current pass commits; successful leases
  are dropped while the catalog is still locked. A row-local I/O failure
  does not undo peer rows successfully settled in that pass.
- At most 64 rows, including temporary run slots, can be present. A serialized
  spec is limited to 64 KiB; the whole catalog to 6 MiB. A managed guest holds
  only the latest finished log. Raw logs are limited to 64 KiB; conversion
  of invalid UTF-8 can expand them to 192 KiB. Transient jobs return their
  logs but do not maintain a history. Administrative disk use is separate
  from guest virtual storage.
- This is not a database transaction across multiple files. An interruption
  during finalization may lose the latest log, leave an orphaned file or
  report an interrupted run. No durability guarantee covers power loss,
  filesystem damage, external edits or two machines using a network share.
  Never delete a lease or reset the home while a client is active.

## What resource control cannot promise

There is no portable user-space way to turn an interpreter fuel unit into a
fixed fraction of a host CPU. Likewise, limiting requested memory bytes does
not cap allocator capacity, temporary translation structures, host reports,
code pages or process RSS. Parsing and translation are bounded by accepted
input shape, not preempted by guest fuel. A host-side fault can terminate a
whole process. Choose a stronger external isolation boundary for hostile
multi-tenant deployment. [Benchmark results](benchmarks.md) only describe
the tested workloads and environments.
