# Resource accounting and isolation

## Pool admission

One managed home has a single logical pool: bytes of memory envelope, bytes of
private storage and millicores of CPU weight. Registrations do not consume it.
A start reserves all three dimensions for every job in its batch before reading
guest inputs or allocating its Wasm instance. Checked arithmetic rejects
overflow or overcommit. A box occupies each configured reservation in full
until it finishes, traps, is cancelled, or its owner exits. A lease cannot be
reused while it is held. Managed commands coordinate using file locks in an
operator-controlled local directory. There is no shared pool between unrelated
homes. In-process SDK runners share capacity when they use the same session.

CPU shares range from 1 to 1000 millicores per box and 1 to 64000 per pool. They
govern fuel allocation and admission, not actual CPU time or OS-level priority.
See [Execution engine](engine.md) for scheduling and timing limitations.

## Memory

The memory envelope is a logical reservation, not a cap on the resident set
size (RSS) of a process. These reservations are deducted before computing
the linear-memory cap:

| Reservation | Bytes |
| --- | ---: |
| Input module size limit | 2 MiB |
| Input Python source size limit | 1 MiB for Python, 0 for Wasm |
| Host allowance | 2 MiB |
| Guest file payloads, if private filesystem enabled | Configured storage quota |

The remainder, limited to the Wasm32 address range, is rounded down to 64 KiB
pages. A Wasm configuration requires at least one remaining page; the Python
configuration requires at least 4 MiB remaining. For example, with 64 MiB
memory and 1 MiB private storage, the cap is 59 MiB for Wasm and 58 MiB for
Python. The interpreter checks linear-memory allocation and growth against that
cap. This accounting assumes a single guest memory, not several independent
memories each entitled to that cap.

The host allowance is a budgeting estimate. ToyBoxes separately bounds
operations such as module/source reads, file metadata and transfer sizes, value
stack height, and raw log bytes. VFS replacements may temporarily hold an
additional payload of up to 64 KiB while the new file is copied. Bounds on
requested bytes are not bounds on the host allocator's actual storage. Other
sources of memory include parser/compiler structures, engine metadata, native
call stacks, the allocator, OS mappings, and CLI state and reports. These
resources are not charged byte-for-byte; memory from a completed guest may be
retained by the allocator or in a host-owned report. A process may fail with
out-of-memory before it reaches a logical quota. A global RSS cap would require
additional OS-enforced isolation or a runtime with fully bounded memory.

## Filesystem and other capabilities

`filesystem = "private"` provides a fresh set of private regular
files in RAM. Its contents are discarded when that guest ends. `"none"`
disables the file capability. Each filesystem holds at most 128 files, with a
maximum 64 KiB payload per file. Zero-byte files count toward the file limit;
payload bytes are charged against storage. A failed replacement leaves existing
contents intact. There is no public guest delete import in this release.
In an ordinary run the store starts empty. On matching checked Linux x86-64,
macOS arm64 (Apple Silicon), and Windows x64 (MSVC) builds, the one-shot [Python file option](cli.md#give-a-one-shot-python-guest-one-local-file)
can preload one explicitly supplied file as `input`. Its bytes count
against the same quota and its contents are discarded after the run.
The storage quota does not measure host disk use (for example catalog and
completed logs).

Paths are UTF-8 relative names, at most 255 bytes, separated by forward slashes.
Empty components, `.`, `..`, backslashes, colons and control characters
are rejected. Names compare case-sensitively by exact UTF-8 bytes. Slashes are
namespace separators, not independently managed directories. The guest has no
links or host filesystem mount; its paths never reach the host filesystem API.

The guest receives only the environment explicitly given in its spec. Keys must
match `[A-Za-z_][A-Za-z0-9_]{0,63}`. At most 64 entries are accepted; a
value may contain up to 4096 UTF-8 bytes with no NUL, and total bytes of
all keys and values may not exceed 16 KiB. The engine does not inherit the
host process environment on the guest's behalf. Secrets explicitly supplied
to a guest can appear in that guest's output; managed configuration and logs
belong in an operator-controlled directory.

The baseline has no TCP, UDP, DNS, direct guest-to-guest communication, native process
execution or ambient WASI. The separate [connected SDK](connected.md) accepts
only operator-provided connected sockets and applies additional I/O limits.
Socket creation and kernel memory are not covered by the memory envelope.
Unsupported network grants are rejected. The
sandbox trusts the embedding host, operating system, and version of Wasmi in
use. Files supplied by the operator should be in directories the operator
controls. Other processes using the same host account or altering those
directories are outside this guest isolation model.

## Module preflight

Before invoking Wasmi, ToyBoxes reads module metadata with wasmparser.
This pass rejects unsupported import signatures, oversized requested initial
memory/tables and excessive module declarations before eager translation.
The runtime retains Wasmi's full validation and instantiation checks.

| Declaration | Limit |
| --- | ---: |
| Core function types / defined functions | 4096 each |
| Function parameters or results | 32 each |
| Imports / exports | 32 / 128 |
| Export-name UTF-8 bytes | 255 |
| Globals | 256 |
| Table and linear memory | One each; at most 4096 table slots |
| Element and data segments | 128 each |
| Element-segment entries, combined | 4096 |
| Data bytes, combined | 1 MiB |
| Code section / individual function body | 1 MiB / 64 KiB |
| Local declarations or slots in a function | 4096 each |
| Local slots across all function bodies | 65,536 |

Custom sections are ignored by the engine. Only plain function types are
accepted. Initial memory uses standard Wasm32 64 KiB pages, and start sections
are disallowed. Exports still need to satisfy the [guest ABI](engine.md).
These checks constrain input size and shape; they do not meter parsing or
compilation by runtime fuel or account for every compiler allocation.
