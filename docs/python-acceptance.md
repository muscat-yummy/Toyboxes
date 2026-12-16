# Python compatibility gates

ToyBoxes has two different Python goals. A small interpreter for useful
offline scripts is the default path. Running unmodified CPython packages
is a separate experiment. The former does not prove the latter.

## Measurements that decide between the paths

| Path | Advantage | Required evidence |
| --- | --- | --- |
| PocketPy in Wasm | A small guest module and no new host permissions. Proven with JSON and a bounded CSV reader on selected scripts. | Exact outputs for an identified subset, fuel and memory for real workloads, no import from arbitrary host paths. See [language scope](languages.md) and [Linux measurements](benchmarks.md). |
| CPython on WASI | Better Python semantics and a larger pure-Python ecosystem. | A pinned guest which boots with a narrowly scoped adapter. No ambient file, clock, process or network capability. Measure boot, stdlib and at least one offline package before changing default limits. |
| Native CPython | Existing packages and platform networking. | Not the unprivileged portable backend: ordinary subprocesses and Python audit hooks are not isolation. No fallback. |
| Another lightweight Python VM | Could save more memory than classic CPython. | Compare the same corpus, under the same process limits and the same hard resource contracts. Benchmarking an empty interpreter is not enough to select a new one. |

Use the [portable archive procedure](install.md) to separate build-tool
requirements from runtime requirements. Mark a package that needs an
operator-supplied interpreter distinctly from an archive with PocketPy included.

## CPython experiment: staged and separate

The [CPython 3.14.2 WASI build instructions](https://github.com/python/cpython/blob/v3.14.2/Tools/wasm/README.md)
use a separate build Python, WASI SDK and runtime files. Its [upstream CI](https://github.com/python/cpython/blob/v3.14.2/.github/workflows/reusable-wasi.yml)
targets WASI Preview 1. A stock WASI guest cannot be used as
`TOYBOXES_PYTHON`: it needs WASI imports rather than the
`toyboxes.source` ingress. The connected SDK accepts preconnected sockets
for explicit core Wasm jobs, not the Python guest profile. Neither an
existing TCP connection nor a larger memory setting changes that ABI.

1. **Inspect.** Pin an upstream release, SDK and hashes, then record the
   actual release guest and stdlib sizes and every imported function.
   [ToyBoxes preflight](isolation.md) has ceilings of 2 MiB module, 1 MiB
   code, 1 MiB data, 4,096 types/functions, 32 imports, 4,096 table slots,
   65,536 local slots across the module, 4,096 per function, and 64 KiB per body.
   Check memory and entry point declarations, and verify the decoder
   and interpreter support every required core Wasm feature. The
   [measured stock CPython 3.14.2 build](cpython-measurement.md) fails
   the baseline size and shape gates. Report rejection for any new
   candidate under the normal profile before changing anything.
2. **Boot a separate opt-in profile.** Add only the typed calls needed
   for a boot with fixed test arguments (`-I -S -c`), bounded output and a
   read-only stdlib in an isolated store. Reject other requests. Do not
   use an ambient WASI context. Charges for immutable input assets and
   decoded data must have explicit entry, size and total limits.
3. **Compare the same source.** Start with arithmetic and UTF-8 output.
   Then run the same script under native CPython of the pinned version
   and the guest using `encodings`, `json`, `re` and one reviewed,
   offline pure-Python package. Record successes and failures, with
   no assumption about wheels, pip, native extensions or subprocesses.
4. **Measure.** Record per-stage errors beginning with default fuel
   and resource bounds. At 16/32/64 MiB logical guest envelopes, run at
   least 20 fresh jobs and note wall time, host CPU, fuel, guest linear
   memory, full process peak RSS and translation work before scheduling.
   Repeat with a 128 MiB per-process address-space ceiling. Run two
   simultaneous, finite guests and confirm isolation and capacity
   release. Repeat on the actual target host before claiming provider
   compatibility. A failing measurement is not permission to weaken
   limits.

## Discord and async networking

A passing offline CPython test is not a running bot.
The stock CPython documentation marks
[`asyncio`](https://docs.python.org/3.14/library/asyncio.html),
[`socket`](https://docs.python.org/3.14/library/socket.html) and
[`ssl`](https://docs.python.org/3.14/library/ssl.html) unavailable on
WASI. [discord.py 2.7.1](https://github.com/Rapptz/discord.py/blob/v2.7.1/requirements.txt)
depends on aiohttp; its [gateway](https://github.com/Rapptz/discord.py/blob/v2.7.1/discord/gateway.py)
uses WebSocket I/O and timed heartbeats. A network experiment first needs
an explicit, nonblocking, cancellable host interface with bounded queues
and workflow-level deadlines, not more guest privileges.

An offline acceptance fixture can check TLS verification with a local
test CA, rejection of the wrong certificate or hostname, finite
WebSocket frame sizes, heartbeat scheduling, reconnect backoff and
clean cancellation. Use only endpoints created by the fixture and
dummy tokens. Ordinary jobs and any compatibility pack without an
explicit grant must still deny communication. Do not claim discord.py
compatibility unless the unmodified pinned package runs that fixture
under the target's resource and capability limits.

For applications that can change, a narrower alternative is a
host-owned event broker: the host retains the verified connection and
any private credentials, and passes structured events to short guest
jobs. Grant specific typed responses rather than arbitrary URLs or raw
TCP. That is a different API, not a CPython or discord.py compatibility
mode. No broker or hosted Discord deployment is included in this
checkpoint.
