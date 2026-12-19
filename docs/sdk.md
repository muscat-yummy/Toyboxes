# Rust SDK

Use the `toyboxes` library in this workspace. In another Rust project, point
Cargo at a trusted checkout (adjust the path):

```toml
[dependencies]
toyboxes = { path = "../Toyboxes" }
```

Build the API docs with `cargo doc --locked --no-deps`. Run the complete
[embedding example](../examples/embed.rs) with
`cargo run --locked --example embed` from the ToyBoxes repository root.

For an end-to-end data workflow, [publish one offline CSV summary](offline-report.md).
The example validates a bounded guest result before writing a new host file.

## In-process batch

```rust
use std::path::Path;
use toyboxes::{Limits, Result, Session, config};

fn main() -> Result<()> {
    let spec = config::load(Path::new("examples/hello.toybox"))?;
    let session = Session::new(Limits::pool_default())?;
    let reports = session.run(&[spec], |_, _| false)?;
    for report in reports {
        if let Some(error) = report.error {
            return Err(error);
        }
        // Do not print arbitrary guest text directly to a terminal.
        println!(
            "{}: {} bytes logged, {} fuel used",
            report.name,
            report.logs.len(),
            report.fuel_used
        );
    }
    Ok(())
}
```

`Session::new(capacity: Limits) -> Result<Session>` creates an in-memory
pool. It does not open a managed home or see CLI reservations. Reuse
one session when callers need to share limits. A fresh session represents
a separate pool.

- `session.run(&[Spec], stop) -> Result<Vec<Report>>` admits and schedules a
  batch in the calling thread. `stop` is an `FnMut(&str, u64) -> bool`:
  return `true` to request cancellation for that guest. It receives the
  name and fuel used at a scheduling boundary. Keep the callback short
  and nonblocking. The host callback is trusted and is not metered.
- `session.used() -> Limits` reports outstanding reservations.
- `config::load(&Path) -> Result<Spec>` parses and validates a trusted
  `.toybox`. `config::direct(&Path) -> Result<Spec>` constructs defaults for
  an explicit `.wasm` or `.py` path. It does not read the guest. Use
  `spec.validate()?` after changing fields.
- `config::parse_bytes(&str) -> Result<u64>` and
  `config::parse_cpu(&str) -> Result<u32>` convert the CLI units.
  `Limits { memory, storage, cpu }` uses bytes, bytes and millicores.
  `Limits::default()` is a guest allocation; `Limits::pool_default()` is
  a pool capacity. See [limits and fields](cli.md).
- `Spec` holds `name: String`, `entry: PathBuf` (absolute UTF-8 host path),
  `runtime: Runtime` (`Wasm` or `Python`), `limits: Limits`, `fuel: u64`,
  `env: BTreeMap<String, String>` and `filesystem: bool`. A caller must
  control the file and its parent directories. Do not deserialize
  untrusted host paths or give clients an unrestricted file selector.

## Run Wasm bytes without a module file

For an application that bundles its guest, use
`Session::run_wasm_bytes(&WasmJob, &[u8], stop) -> Result<Report>`.
The SDK takes the module bytes directly; it does not read an entry path,
manifest, or managed pool. This is for compatible core Wasm only, not
Python source, connected jobs, or native code.

For example, save this as `examples/embed_bytes.rs` in the source checkout
and run `cargo run --locked --example embed_bytes`. The compiler embeds the
existing hello guest; the executable does not need the Wasm file at runtime.

```rust
use toyboxes::{Limits, Result, Session, WasmJob};

fn main() -> Result<()> {
    let session = Session::new(Limits::pool_default())?;
    let job = WasmJob::new("hello", Limits { storage: 0, ..Limits::default() });
    let report = session.run_wasm_bytes(
        &job,
        include_bytes!("hello.wasm"),
        |_, _| false,
    )?;
    if let Some(error) = report.error {
        return Err(error);
    }
    println!("{}: {} bytes logged", report.name, report.logs.len());
    Ok(())
}
```

`WasmJob::new` takes the guest limits explicitly. It starts with default fuel,
an empty guest environment, and private files disabled. The caller can opt in
to the same quota-limited private filesystem, not to host files or network
access. Normal module validation, session reservations, and fuel accounting
still apply. The callback can request cancellation at a scheduling boundary,
as with `Session::run`. Reuse the session to share capacity across calls.
The caller's module buffer is host-owned memory outside the guest quota.

## In-memory private input and output

Use `session.run_with_private_io(spec, input: &[u8]) -> Result<Vec<u8>>`
to run one ordinary Wasm or Python guest synchronously. The guest reads
the supplied bytes from the private file `input` and writes its binary
result to the private file `output`. Supply a trusted `Spec` as usual:
ToyBoxes still loads the guest from its configured entry.

```rust,no_run
use std::path::Path;
use toyboxes::{config, Result, Session};

fn convert(session: &Session, input: &[u8]) -> Result<Vec<u8>> {
    // This trusted manifest points to a compiled Wasm guest that reads
    // private "input" and writes private "output".
    let spec = config::load(Path::new("converter.toybox"))?;
    session.run_with_private_io(spec, input)
}
```

- The manifest must enable private filesystem access and reserve positive
  storage. Input is capped at 64 KiB and must fit the configured storage.
  Both private files and any others the guest writes share that storage
  quota. The usual session reservations and guest fuel still apply.
- Output is returned only on success. A present but empty `output` returns
  an empty vector; a successful guest that does not create `output` returns
  `E_NOT_FOUND`. No logs or stop callback are exposed by this method.
  Use the unchanged `Session::run` API for reports and cancellation.
- No host paths are accepted for input or output data. No temporary data
  files, stdout writes, or managed home are used. The method does not grant
  connected I/O or any additional guest permissions. The caller owns the
  supplied bytes and the returned vector outside the guest quota.

### Pass two byte slices

`session.run_with_private_io_pair(spec, primary: &[u8], auxiliary: &[u8])
-> Result<Vec<u8>>` stages the slices as private `input` and `input2`.
They share one input byte limit: the smaller of the configured private
storage and 64 KiB. Both staged files and anything the guest writes count
against that storage. The same success rules apply: an empty `output` is
valid, but a successful guest without `output` returns `E_NOT_FOUND`.

For a freezer comparison, load the two 12-byte fixtures into the
application and pass a trusted manifest for a guest that reads both private
files and writes its comparison to `output`. The bundled
[Python comparison source](../examples/python/freezer-compare.py) shows the
calculation, but logs its result instead of writing `output`. For a Python
guest, use an SDK build with the embedded Python runtime.

```rust,no_run
use std::{fs, path::Path};
use toyboxes::{Result, Session, config};

fn compare(
    session: &Session,
    manifest: &Path,
) -> std::result::Result<Vec<u8>, Box<dyn std::error::Error>> {
    let primary = fs::read("examples/python/freezer-a.bin")?;
    let auxiliary = fs::read("examples/python/freezer-b.bin")?;
    let spec = config::load(manifest)?;
    let output: Result<Vec<u8>> =
        session.run_with_private_io_pair(spec, &primary, &auxiliary);
    Ok(output?)
}
```

Here the application opens the fixture paths. The method receives only
their bytes, reuses the caller's session, and does not use the CLI, a
managed home, or temporary data files.

## Optional connected jobs

[Connected I/O](connected.md) documents the separate Cargo feature and
`ConnectedJob` type. Neither a `Spec` nor a regular session run can hold
this permission. The [UDP example](../examples/connected.rs) uses only
operator-created loopback sockets and grants one send.

## Persistent registration

Construct `Managed::new(home: PathBuf)` with a private local path. The CLI
reads `TOYBOXES_HOME`; library callers provide the path explicitly.
Each call below takes `&self` and returns `toyboxes::Result<T>`.

| Call | Success value | Effect |
| --- | --- | --- |
| `init(Limits)` | `()` | Create the on-disk pool once |
| `create(Spec)` | `()` | Register settings and entry path |
| `start(&[String])` | `Vec<Report>` | Run a named batch in the foreground |
| `stop(&str)` | `()` | Request cancellation of an active guest |
| `restart(&str)` | `Report` | Stop, wait, run a fresh instance |
| `run(Spec)` | `Report` | Run once, using an existing pool if present |
| `list()` | `Vec<Record>` | Read registrations and status |
| `stats()` | `Stats` | Read capacity, reservations and active count |
| `logs(&str)` | `String` | Read the last available managed log |
| `remove(&str)` | `()` | Drop an inactive registration and its log |

Calls using the same home cooperate through local file locks. Inputs and
state live outside the guest VFS. A missing home selects a one-shot pool
for `run` only. See [lifecycle and recovery](cli.md) before creating a
long-running supervisor.

`Managed::run_with_input_file(Spec, &Path)` is a separate one-shot operation
for ordinary Wasm or Python, with no persistent registration or managed
home. It uses the [same trusted-file and private storage rules](cli.md#give-a-one-shot-wasm-or-python-guest-one-local-file)
as the CLI. The older `Managed::run_python_with_input_file` remains Python-only.

## Results and guest interface

A host-side failure is `Err(Error { code, message })`. A scheduled guest
can fail even when the outer `Result` is `Ok`. Inspect **every**
`Report { name, fuel_used, logs, error }`. `error: Option<Error>` distinguishes
completion from a trap, cancellation or exhaustion. Treat `logs` as
untrusted data. These structures are also used by [CLI JSON](cli.md).

For guests, see [imports](engine.md), [minimal logger](../examples/hello.wat)
and [private file example](../examples/receipt.wat). Guests import a small
Wasm ABI, not this host Rust library. No Rust host functions are handed
through to the guest automatically.
