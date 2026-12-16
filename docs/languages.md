# Running Python and choosing a language runtime

ToyBoxes runs compatible **core Wasm** modules and **a subset of Python**.
It does not run native binaries, arbitrary WASI programs or containers.
The default build interprets a [PocketPy 2.2.1](https://github.com/pocketpy/pocketpy/tree/v2.2.1)
VM inside Wasm. A `.py` file is data for that guest, never an argument to a
host Python executable.

## Try a private data-processing job

From the repository root, with the default CLI on `PATH`:

```sh
toyboxes run examples/python/main.py --memory 64MiB
toyboxes run examples/python/report.toybox --json
```

The [script](../examples/python/main.py) filters readings, serializes a
report to its private filesystem and reads it back. The first invocation
prints `Above 30 : [33, 37]`. The [manifest](../examples/python/report.toybox)
sets `LIMIT` to `34`; in the JSON response, `data[0].logs` contains
`Above 34 : [37]` followed by a newline. There is **no** `report.json` on the
host: private files disappear at the end of a run.

```python
import toyboxes

name = toyboxes.env("NAME") or "guest"
toyboxes.write("greeting.txt", ("hello " + name).encode())
print(toyboxes.read("greeting.txt").decode())
```

| Guest call | Return value |
| --- | --- |
| `toyboxes.env(key: str)` | Configured string, or `None` if absent. No host environment inheritance. |
| `toyboxes.read(path: str)` | File contents as `bytes`, or `None` if absent. An empty file returns empty bytes. |
| `toyboxes.write(path: str, payload: bytes)` | Bytes written. Replaces the file; no append or implicit text encoding. |

Invalid requests, unavailable permissions and quota errors raise
`RuntimeError` with the [host status code](engine.md#guest-abi).
Set `filesystem = "none"` to deny file access. The default private
filesystem accepts relative paths, up to 128 files and 64 KiB per file,
subject to the storage quota. See [isolation](isolation.md). Any guest
can print its own configuration, data or traceback. Never give it secrets
that should not appear in logs.

## Read a small CSV export

```sh
toyboxes run examples/python/csv-report.toybox
```

The [same script](../examples/python/csv_report.py) runs unchanged on
CPython. It reads a small CSV with CRLF, quoted delimiters, doubled quotes
and an embedded newline, then prints three temperature readings. The
manifest sets a 9 MiB logical memory envelope and disables guest files;
the program works from an in-memory string.

The bundled `csv` is a first-party subset, loaded from read-only source
inside the Wasm guest on first import. Use `reader(lines)` or
`DictReader(lines, fieldnames=None, restkey=None, restval=None)`.
Supply one physical text line per item, preserving line endings where
embedded newlines matter. Both use the default `excel` dialect; supported
overrides are a single printable ASCII delimiter other than the double
quote, and `strict=True`. Readers expose `line_num` and `DictReader`
exposes inferred or supplied `fieldnames`. Limits are 4,096 characters
per field, 16,384 per input record (including line endings), and 128
fields per row. Exceeding a limit raises `csv.Error`, or the runtime
can exhaust fuel or linear memory first.

There is no writer, sniffer, dialect registry, non-default quote/escape
character or numeric coercion. `csv` never opens a file; reading an
operator-supplied buffer or a sandbox-private file is a separate step.
Do not treat these tests as coverage of the full CPython module.

Run `python3 scripts/check-python-compat.py --binary target/release/toyboxes`
with a default build to compare two shared fixtures against local CPython.
There is no need to install Python to run either guest.

A Linux x86-64 release build matched CPython 3.12.16 in both fixtures.
The three-reading report used **37,955,789 fuel** and one measured
**5,448 KiB peak process RSS** under a 128 MiB virtual-address-space
ceiling (default 250 millicores, 9 MiB logical guest envelope). Seven
fresh report invocations without the ceiling had 649 ms median wall
time. A separate 100-row unquoted input summed correctly under 250
million fuel (181,588,438 used; 10 MiB logical, 1 core). The 100 million
default fuel is not sufficient for every CSV. These workload observations
are neither process-memory guarantees nor whole-service benchmarks.

## Keep helpers separate in an offline report

A [first-party two-module study](python-module-freeze.md) compares a
single linked entry with real imports in a separately built, explicitly
selected research guest. It does not change the stock interpreter or add
a filesystem import path.

## Compatibility and resources

- Use one UTF-8 script up to 1 MiB, without embedded NUL bytes. There is no
  import path to the directory containing it. Functions, loops, lists,
  dictionaries, comprehensions, strings and small JSON reports are the
  primary use case. Integer arithmetic uses PocketPy's 64-bit integer type,
  not CPython's arbitrary-precision `int`. Neither the language nor its
  modules guarantee CPython semantics. For example, generator expressions
  inside function calls are not supported; use an explicit loop.
- Selected modules include `math`, `json`, `base64`, a limited `sys`
  and the `csv` reader subset above.
  No `pip`, PyPI packages, native extensions, host `open`, `os`, clock,
  standard input, threads, `asyncio`, DNS, sockets, TLS or WebSockets.
  `discord.py` is **not supported**. Disabling restrictions is not a
  compatibility mode.
- Fuel pays for interpreter initialization, parsing, execution, imports,
  output and shutdown. It is neither Python bytecodes nor CPU time. Very
  small budgets can fail **before line one**. A runaway loop terminates
  with `E_FUEL`. A Python error normally emits a traceback and `E_TRAP`.
  Logs are limited to 64 KiB; excessive output terminates the guest.
  Allocation failure can trap rather than raising a catchable `MemoryError`.
- The supplied module declares 18 initial 64 KiB pages (1.125 MiB). This
  is **not** its peak or the process RSS. At least 4 MiB of guest linear
  memory must remain after reservations. See [accounting](isolation.md) and
  [benchmarks](benchmarks.md) before sizing a host. A 32 MiB manifest on a
  larger machine is not proof of operation on a 32 MiB host.
- `cargo build --release --locked --no-default-features` omits the embedded
  interpreter. The reviewed [detached PocketPy pack](python-pack.md)
  packages that existing option for offline use. The operator can set
  `TOYBOXES_PYTHON` to the absolute path
  of a reviewed guest, e.g. `runtimes/python/pocketpy.wasm` resolved against
  this checkout. This is a **host-side override** even in the default build.
  An invalid override fails rather than falling back. The guest receives the
  entire source; the operator must authenticate external runtimes. Validation
  and capability checks do not prove that a replacement implements Python.
  See [build inputs and license notices](../runtimes/python/).

## Decision record

The requirement was to reject oversized guest allocations before use,
charge work even inside a library or parser, and run without OS privilege
or a JIT. The boundary must protect the host even if an interpreter is
incorrect. The following are engineering judgments, **not** comparative
measurements. Licenses identify upstream candidates, not a complete
dependency audit for adopting another VM.

| Candidate | Existing code and packages | Resource and integration trade-off |
| --- | --- | --- |
| **[PocketPy](https://github.com/pocketpy/pocketpy/blob/v2.2.1/include/pocketpy/config.h), MIT** | Scripting subset; no CPython extensions or full standard library. | Chosen. The C interpreter fits in a 370,569-byte guest with OS, DLL and thread support off. Parsing, GC and C routines execute under the same Wasm metering. A second interpreter layer costs startup and throughput. |
| [CPython WASI](https://github.com/python/cpython/tree/main/Platforms/WASI), [PSF](https://docs.python.org/3/license.html) | Best candidate for Python semantics and many pure-Python packages. Native wheels do not target this ABI. [ensurepip](https://docs.python.org/3/library/ensurepip.html) is unavailable. | Tier 2 upstream build, but not a drop-in ToyBoxes module. Requires a new guest profile, a limited WASI adapter, packaged stdlib and a larger module budget. Measure before promising constrained hosts. |
| [RustPython](https://github.com/RustPython/RustPython#WASI), MIT | Standalone WASI build can freeze stdlib; native SSL and pip instructions do not establish WASI networking or wheel support. | Optional JIT can stay off. Investigate as a separate guest; embedding natively would require independently metering Rust built-ins and allocations. Frozen code trades I/O for larger binary and translation cost. |
| [MicroPython](https://github.com/micropython/micropython), MIT | Small subset and port-specific modules. MicroPython async support is not CPython package compatibility. | Strong low-memory alternative. [Official WebAssembly](https://github.com/micropython/micropython/tree/master/ports/webassembly) relies on Emscripten/JS glue. The [experimental WASI build](https://github.com/simonw/micropython-wasm/blob/main/scripts/build_micropython_wasi.py) uses exception handling not supported by [Wasmi](https://github.com/wasmi-labs/wasmi#webassembly-features). A dedicated port needs ongoing maintenance. |
| [PyPy](https://github.com/pypy/pypy/blob/main/LICENSE), MIT plus component notices | Broad compatibility in native mode but [sandboxed extension support differs](https://doc.pypy.org/faq.html). | Its [old sandbox](https://doc.pypy.org/sandbox.html) is unmaintained and uses an external controller. Disabling JIT alone gives no equivalent allocation or fuel boundary. |
| [Monty](https://github.com/pydantic/monty/blob/main/crates/monty/Cargo.toml), MIT AND Python-2.0.1 | Python subset, explicit host interactions. | Useful for tool calls. [Worker limits](https://pydantic.dev/docs/monty/concepts/resource-limits/) are not a per-session lifetime fuel budget. A native worker adds a second enforcement model. |
| Partial AOT: [mypyc](https://mypyc.readthedocs.io/en/latest/introduction.html), [MIT](https://github.com/python/mypy/blob/master/LICENSE) | Typed Python modules become CPython C extensions. | May help measured hotspots but does not remove the interpreter or isolate native code. |
| Direct Python → Wasm: [Waspy](https://github.com/anistark/waspy), MIT | Typed subset; not general Python or a package manager. | Potential small, fast numeric guests. Compile offline, review generated imports and adapt entry points before admission. Compiler work cannot be charged as ordinary guest instructions on the host. |
| Custom bytecode | Full control over a new subset; no inherited stdlib, wheels or Python semantics. | Reject for now. Owning parsing, exceptions, GC, debugging, metering and compatibility indefinitely is a poor trade without evidence the existing guest cannot satisfy a concrete workload. |

A native CPython subprocess could run more unmodified applications, but
a subprocess by itself is not isolation. Python's
[audit hooks](https://docs.python.org/3/library/sys.html#sys.addaudithook)
are not a security boundary. A future native backend would require explicit
operator selection, independently enforced platform-specific containment
and a hard failure when unavailable. It must not silently replace Wasm.

### What would it take to run a Discord bot?

Upstream CPython explicitly excludes
[asyncio](https://docs.python.org/3/library/asyncio.html),
[socket](https://docs.python.org/3/library/socket.html) and
[ssl](https://docs.python.org/3/library/ssl.html) on WASI.
[discord.py](https://github.com/Rapptz/discord.py/blob/master/requirements.txt)
depends on aiohttp and uses an [asynchronous WebSocket gateway and heartbeat](https://github.com/Rapptz/discord.py/blob/master/discord/gateway.py).
Providing just an HTTP request function, or granting TCP, cannot make this
work. An offline package set, a schedulable event loop, asynchronous DNS
and transport, certificate verification, reconnect handling and heartbeat
timing would all need tests. Start with a local mock gateway and no secrets.
A separate capability-based event adapter could serve small scripts, but
requires application changes and would **not** imply discord.py compatibility.

Do not advertise a CPython or Discord compatibility pack until an exact
guest build loads a published, pinned dependency set offline, imports
`discord` and `aiohttp` without changes, and runs a representative bot
against a local mock. Record import/startup time, fuel and peak process RSS.
The mock should exercise certificate validation, REST, Gateway WebSocket
identification, heartbeat/acknowledgment, one delivered event and
reconnection. Negative checks must still reject unauthorized peers,
credentials and access to ambient host I/O. Record the exact Python,
package and SDK versions, and measure real deployment limits separately.
The CSV fixture only verifies the declared offline reader subset.

### Sequencing and extension criteria

1. Keep one store, heap, interpreter state, file store, log and fuel account
   per run. The [batch preparation experiment](embedded-batch-review.md)
   shares immutable embedded interpreter code only within one foreground
   batch, never an initialized Python VM or guest state. PocketPy reads
   bundled Python source modules on import; included strings still cost storage.
2. Measure cold and repeated runs, translation time, peak process memory,
   per-instance growth and total fuel with 1, 2 and 4 independent boxes.
   For 32/64/128 MiB host claims, repeat under real external limits and
   record failures. Include imports, JSON, CPU-bound loops and denied I/O.
   Any broader cache would need new evidence and separate accounting:
   key by content, engine version and policy, bound retention and never
   share guest heaps, callbacks or mutable globals.
3. Prototype a separate CPython compatibility pack only against an explicit
   package corpus. Load vetted read-only stdlib modules on demand, with
   separate caps on decompression, cache and import work. Avoid live pip
   installs. Test each extension against the actual target.
4. Other candidates: [Lua](https://www.lua.org/manual/5.4/manual.html#lua_sethook)
   ([MIT](https://www.lua.org/license.html)) and [QuickJS](https://bellard.org/quickjs/)
   (MIT) as stripped Wasm guests. Lua instruction hooks do not meter C
   functions; [QuickJS interrupts](https://bellard.org/quickjs/quickjs.html)
   are not an equivalent fuel budget. [Ruby.wasm](https://github.com/ruby/ruby.wasm)
   provides a WASI port, not this ABI or full networking; audit all bundled
   gems and interpreter notices first. None of these is a supported runtime
   today.
