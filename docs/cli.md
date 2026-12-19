# CLI and .toybox reference

## One-shot and managed runs

`toyboxes run FILE` accepts a `.wasm`, `.py` or `.toybox`. If the state
directory does not exist, it runs without writing state, with a separate
pool for that invocation. If the directory exists, the job must fit the
initialized pool. It occupies a temporary slot while active and keeps no
log file afterwards. Damaged state never selects an unrestricted fallback.

The CLI uses `TOYBOXES_HOME`, or `.toyboxes` relative to the working
directory. Use one **trusted, private, local directory** per pool. All
cooperating clients must use that same location. The filesystem must support
exclusive file locks and replacement by rename. On Unix, do not grant
group or other users write access to the state directory. The operator controls
configuration files, their directory trees, guest input paths and state.
Do not treat an untrusted checkout as a safe working directory or accept
arbitrary manifests as guest data.

| Command | Effect |
| --- | --- |
| `init [--memory 128MiB] [--storage 8MiB] [--cpu 1core]` | Use a new or empty dedicated directory. Existing pools are never overwritten. CPU capacity is 1 to 64000 millicores. |
| `resize --memory SIZE --storage SIZE --cpu SHARE` | Change the configured logical capacity of an existing idle pool. Specify all three limits. |
| `doctor` | Report runtime selection and pool metadata without loading a guest, opening state, or recovering leases. |
| `check-config FILE.toybox [--details]` | Check settings and entry file metadata without loading a guest or opening state. Add `--details` for the effective settings. |
| `check-wasm FILE.toybox` | Check Wasm module preparation and the guest ABI without instantiating or running the guest. |
| `create FILE.toybox [FILE.toybox ...]` | Save validated settings snapshots and absolute entry paths. With several manifests, save the whole set together. Does not copy or compile guests. |
| `update NAME FILE.toybox` | Replace the saved settings of an inactive persistent registration without deleting its last result or log. Does not start the guest. |
| `start NAME [NAME...]` | Admit all listed guests as one batch and run them in the foreground. |
| `stop NAME` | Request cancellation at a scheduler boundary. No effect if registered but inactive. |
| `restart NAME` | Request stop if active, poll for release, then attempt a [fresh foreground run](foreground-recovery.md). The polling deadline is five seconds; no automatic retry. |
| `list` | Show names, state, reservations and stored fuel totals. No environment values. |
| `stats [--details]` | Show capacity and active reservations. Add `--details` for remaining logical capacity and active slots. These are not OS measurements. |
| `logs NAME` | Print the last available managed log after completion, failure or stop. No live tail. |
| `remove NAME` | Delete the inactive registration and its log. Leaves source files and pool intact. |
| `run FILE [--memory SIZE] [--storage SIZE] [--cpu SHARE] [--fuel N]` | Execute once. Explicit flags override validated manifest values or direct-run defaults. |
| `run FILE.toybox --input-file HOST_FILE` | Linux x86-64, macOS arm64 (Apple Silicon), and Windows x64 (MSVC). Copy one trusted local file into a one-shot Wasm or Python guest's private filesystem. Requires an absent pool home. |
| `run FILE.toybox --input-file FIRST --aux-input-file SECOND` | Copy two trusted local files into a one-shot guest's private filesystem. Same platform and absent-pool rules as single file input. |
| `run FILE.toybox --input-stdin` | Read one finite redirected regular file or pipe into private `input`. Linux x86-64 and macOS arm64 only; requires an absent pool home. |
| `run FILE.toybox --output-stdout` | Export the private file `output` after a successful one-shot Wasm or Python run. Requires nonterminal stdout and an absent pool home. |
| `run FILE.toybox --output-base64 --json` | Return the private file `output` as Base64 in the JSON success response of a one-shot run. Requires an absent pool home. |
| `run FILE.toybox --input-file INPUT --output-file ABSOLUTE_NEW_PATH` | Save private `output` to a new local file after a successful one-shot run (GNU/Linux x86-64 only). |
| `--help`, `--version` | Print the command summary or package version. |

Use `toyboxes` before each command. Resource flags take separate values.
Add `--json` once for machine-readable output, except in raw output mode.
No background daemon is started.

See [First managed batch](managed-quickstart.md) for the archive-based
exercise in a disposable pool.

Example from the repository root in a fresh, writable working directory:

```sh
toyboxes check-config examples/receipt.toybox
toyboxes init --memory 256MiB --cpu 0.5core
toyboxes create examples/hello.toybox
toyboxes create examples/receipt.toybox
toyboxes start hello receipt
toyboxes logs receipt
toyboxes restart hello
toyboxes list --json
toyboxes stats
toyboxes remove receipt
toyboxes remove hello
```

The two guests reserve 125 and 250 millicores respectively. The receipt
guest reads `BATCH` from its manifest, writes `batch.txt` to its private
filesystem, reads it back and logs `batch-042`. The file does not survive
the run. To stop a longer job, run `toyboxes stop NAME` in a second terminal.

The catalog accepts up to 64 registrations including running transient jobs,
with a 64 KiB limit per serialized spec. A registration must fit the pool
alone; only active guests reserve capacity. A batch rejected at admission
does not run any of its guests. After execution begins, one trap need not
stop peers. At the next start ToyBoxes reads the guest file again, using
the registered settings. Editing a manifest alone does not change the saved
settings; use `update` on the inactive registration.

States: `created`, `running`, `stopping`, `succeeded`, `failed`, `stopped`,
`interrupted`. A later catalog operation can recover an interrupted owner
when its OS lease is free. Re-check `list` after a stop request. Status
and logs are snapshots, not progress streams.

### Register several guests together

In a new initialized pool, the two `create` commands above can be replaced
with one command:

```sh
toyboxes create examples/hello.toybox examples/receipt.toybox --json
```

ToyBoxes reads only the explicitly listed manifests, in argument order.
It does not scan directories or expand wildcards; a shell may expand a
pattern before invoking ToyBoxes. The usual manifest, registration
size and pool-fit checks apply. Each registration must fit the empty
pool on its own, and there is room for at most 64 catalog entries.
Creating registrations neither reserves capacity nor loads or runs guests.

ToyBoxes loads all manifest settings first, then checks the catalog in
argument order. A later manifest load error can therefore be reported
before an earlier registration conflict. New rows are saved in one
catalog commit only after all members pass. Manifest load errors keep
their usual code and identify the argument position without echoing its
path. For details, check that manifest separately with `check-config`.
Registration member errors also identify the position; pool-wide lock
or catalog I/O errors do not. Normal recovery can update abandoned
records independently of creation.
Sidecar cleanup can fail after the catalog commits; check `list` before
retrying. This is not a crash-recovery or durability guarantee.

With several manifests, plain output prints one `created: NAME` per
registration. JSON returns `{"created":["hello","receipt"]}` in `data`,
with names in argument order. With one manifest, the existing
`{"action":"created","name":"hello"}` shape remains unchanged.

### Resize an idle pool

Use `stats --details` to check the current limits and active reservations.
For example, two jobs requesting 48 MiB each can individually fit a
64 MiB pool but not run together. If you intend to reserve 96 MiB for
that batch, inspect the host separately and explicitly supply the new
logical capacities. With a pool already configured for 8 MiB storage
and 1 core, keep those limits by passing them again:

```sh
toyboxes resize --memory 96MiB --storage 8MiB --cpu 1core --json
```

All three flags are required, in any order. This changes the configured
pool limits, not the host's available RAM, storage or CPU. It does not
start a batch or promise admission: the batch must also fit the other
resource and active-slot limits when you start it.

The pool must already exist and have no active reservations; if it is
active, the command returns `E_BUSY`. Each saved registration must fit
the new empty pool individually; idle jobs are not summed. No guest
files are read or run, and the resize itself retains existing logs.
Normal catalog recovery can mark an abandoned execution interrupted.
A later sidecar cleanup error can be reported after the resize commits;
recheck `stats` before retrying.

### Update an inactive registration

Before removing the inactive `hello` from the example above, in the same
checkout and pool, copy `examples/hello.toybox` to
`examples/hello-next.toybox`. Edit the trusted copy's `cpu` setting to
`"0.25core"`, which fits that example pool. Keep `name = "hello"` and
`entry = "hello.wasm"`; the entry is relative to the copied manifest.

```sh
toyboxes update hello examples/hello-next.toybox --json
toyboxes list --json
toyboxes start hello --json
```

The update target must already exist, be persistent and be inactive.
The name in the validated manifest (explicit or inferred) must exactly
match the target. A missing registration returns `E_NOT_FOUND`; an
active or transient one returns `E_BUSY`; a name mismatch returns
`E_CONFIG`. The replacement must pass the same serialized-size and
empty-pool fit checks as `create`. This does not reserve capacity for
the next start. Normal catalog recovery may first mark an abandoned
execution as `interrupted`. A later sidecar cleanup error may be reported
after the replacement commits; recheck `list` before retrying.

The replacement itself changes only saved settings. State, billed fuel,
error and logs still describe the last attempt, if any. Those historical values
do not describe a run under the new limits. `update` does not load,
compile or run guest code; the next explicit start uses the new snapshot.

### Preparation failure before a named start

`start` and `restart` identify the first registered sandbox whose input
could not be prepared for the new attempt. For example:

```text
E_IO: batch not started: could not prepare sandbox 'receipt': No such file or directory (os error 2)
```

The original error code and reason remain. The added context names only
the registration. No guest in that attempt ran. All requested rows are
marked `failed` with the same batch-level cause, zero fuel and empty logs;
this does not mean that each row's input failed on its own. Later entries
may not have been checked. Admission and state-settlement errors retain
their own diagnostics. This context does not apply to `run`.

Check the named registration locally with `toyboxes list --json`. Restore
its intended file or [update the inactive registration](#update-an-inactive-registration),
then explicitly
issue `toyboxes start hello receipt` again (or `toyboxes restart receipt`
for a single restart). `check-config --details` can check a manifest and
entry metadata, but it does not prepare the input or guarantee that the
registered job will start. No automatic retry is scheduled.

### Give a one-shot Wasm or Python guest one local file

With a matching checked build for Linux x86-64, macOS arm64 (Apple Silicon),
or Windows x64 (MSVC), `toyboxes run FILE.toybox --input-file HOST_FILE`
accepts one explicit trusted local regular file. Use an ordinary Wasm or
Python manifest with `filesystem = "private"` and nonzero storage. Set
`TOYBOXES_HOME` to a fresh nonexistent path in a private local directory you control;
do not initialize that path. An existing home is refused, not bypassed.
For example, in a POSIX shell, given such a manifest and local text file:

```sh
work=$(mktemp -d) &&
TOYBOXES_HOME="$work/absent-pool" toyboxes run ./example.toybox --input-file ./readings.txt
```

On Linux and macOS, use a relative or absolute path to a regular file on a
local filesystem. The final path component must not be a symlink. Do not
use stdin, FIFOs, devices, host mounts, or untrusted parent directories.
Keep the file and its path unchanged during the run.

On Windows, use a fully qualified drive-letter path such as
`C:\Lab\readings.bin`, with backslashes, on a directly mounted fixed NTFS
volume. Keep the path within 259 UTF-16 code units. Avoid leading and
trailing spaces, trailing dots, and aliases such as SUBST. Relative and
extended paths, network shares, device names, alternate data streams,
reparse points along the path, and offline or cloud-placeholder files
are unsupported. Use a direct drive mapping and a stationary local
directory you control. The checks do not detect every drive alias or
protect against concurrent directory or drive-map changes. Do not edit
the file during the run. Synchronous disk operations can still block.

The host read is capped at the smaller of the
configured storage allowance and 65,536 bytes. The guest
receives only the bytes, under the private file name `input`. Wasm
uses the existing [private file read import](engine.md#guest-abi); Python
calls `toyboxes.read("input")`. The copy is ready before execution and
counts against the guest storage quota. Guest changes do not modify the
source file or persist after exit. This is not a host mount or
a new network or OS permission. Use only trusted local directories;
this option does not protect against malicious filesystem changes or races
and does not guarantee I/O latency. Python runtime selection is unchanged.

The flag is not available with direct `.py` or `.wasm` files or managed
commands. Unsupported targets refuse the operation without opening the
input file. See the [Wasm sensor summary](wasm-file-input.md) or the
[Python freezer summary](python-file-input.md) for complete examples.

### Give a one-shot guest two local files

Pair `--input-file FIRST` with `--aux-input-file SECOND`. The two paths
must independently satisfy the [local file rules above](#give-a-one-shot-wasm-or-python-guest-one-local-file).
Both inputs share one byte limit: the smaller of the configured private
storage and 65,536 bytes. The bytes occupy `input` and `input2`,
respectively. ToyBoxes reads the primary file first, regardless of flag
order, checks each trusted file independently, and stages both before
the guest executes. Keep both files stable: this is not an atomic
two-file snapshot. The guest cannot see either host path, and neither
copy persists after the one-shot run.

If reading either file fails, the error keeps its existing code and names
the flag to check: `--input-file` for the primary file or
`--aux-input-file` for the auxiliary file. For example, if the second file
does not fit after the first, `E_SIZE` reports
`--aux-input-file: input exceeds remaining combined file byte limit`.
The diagnostic does not include either path or the actual file size.
Errors before the file reads are not labeled with a file role.

For example, from the checkout root in a POSIX shell:

```sh
work=$(mktemp -d) &&
TOYBOXES_HOME="$work/absent-pool" toyboxes run examples/python/freezer-compare.toybox \
  --input-file examples/python/freezer-a.bin --aux-input-file examples/python/freezer-b.bin --json
```

The report's `logs` field contains this comparison followed by a newline:

```json
{"samples":6,"changed":1,"crossed_warm":1,"sum_delta_tenths":12,"max_abs_delta_tenths":12}
```

Auxiliary input needs a manifest and the primary file flag. It cannot
be combined with `--input-stdin` or used with managed commands. Use
ordinary output or `--json`. If the guest writes the private output file,
you can instead use `--output-stdout` with redirected stdout or
`--output-base64 --json`, under their usual rules. An existing pool home
is refused.

### Read a finite input from stdin

On Linux x86-64 or macOS arm64, `toyboxes run FILE.toybox --input-stdin`
can read an already-open regular file or pipe supplied by the operator.
Use a trusted, finite binary source, not a terminal, and use private
storage with an absent pool home as for `--input-file`. The two input
flags cannot be combined. Windows and other targets refuse this mode
without inspecting or reading stdin; supported platforms can still
use `--input-file` under its own rules.

Admission and guest preparation finish before the host reads data. The
CLI stages all bytes through EOF into the fixed private file `input`
before running the guest. The cap is the smaller of configured storage
and 65,536 bytes; at the cap, a single extra byte detects overflow.
The host refuses oversized or unreadable input without running the guest.
An empty input is a real empty private file. The guest does not read
from host stdin, and without this flag the CLI does not read stdin.

Do not share the stream with another reader. A pipe may block until
the producer closes its write end. This mode has no input timeout.
ToyBoxes does not know the producer's exit
status; check both commands in a pipeline. Add `--output-stdout`
for binary output instead of logs, or keep normal output (including
`--json`). See the [freezer pipeline](private-output.md#pass-the-result-to-another-guest).

### Export a private file to stdout

Use `toyboxes run FILE.toybox --output-stdout` with an ordinary Wasm or
Python manifest, `filesystem = "private"`, nonzero storage, and a fresh
nonexistent `TOYBOXES_HOME`. The guest writes the fixed private name
`output` using its existing file API. This file is charged to the same
storage quota as all other private files and is at most 65,536 bytes.
You can also pass the existing `--input-file HOST_FILE` on its supported
targets and under its local-file restrictions.

Use a binary-preserving pipe or redirect stdout to a new file in a
trusted directory. The CLI rejects terminal stdout and `--json` in this
mode. It writes only the exact file bytes, with no appended newline,
report or guest logs. Diagnostics go to stderr. An existing empty
`output` succeeds with zero bytes; a missing one is `E_NOT_FOUND`.
Validation, setup and guest failures emit no bytes to stdout. A host
write or flush error can leave a partial file or stream, and a shell
can create or truncate its redirection target before the CLI starts.
Check the exit status before using the result. No pool, host output
path, or new guest permission is provided by this mode.

See [Convert freezer readings to big-endian bytes](private-output.md).

### Export a private file in JSON

Use `toyboxes run FILE.toybox --output-base64 --json` when the consumer
expects text. Like raw export, this requires an eligible one-shot manifest
with private filesystem, nonzero storage and a fresh absent pool home.
It uses the same fixed private file `output` and 65,536-byte limit.
Do not combine it with `--output-stdout`. File input and raw stdin keep
their own platform restrictions.

A success response contains this object in `data`:

```json
{"schema_version":1,"encoding":"base64","byte_length":0,"content":""}
```

This is the exact empty-file case. Otherwise `content` is padded ASCII
[RFC 4648 Base64](https://www.rfc-editor.org/rfc/rfc4648.html#section-4)
with no line breaks and `byte_length` is the decoded byte count. A
65,536-byte file encodes to 87,384 characters before JSON framing.
The response contains no guest logs. ToyBoxes emits no private bytes
until the guest has completed successfully and `output` exists. A
failed JSON response has no `data`; do not use partial stdout on a
write failure. Successful delivery to stdout does not prove the
consumer kept it or that a file is durable. This mode does not add a
host destination path.

See [Read Base64 output in PowerShell](private-output.md#read-base64-output-in-powershell).

### Save private output to a new file

On GNU/Linux x86-64, use
`toyboxes run FILE.toybox --input-file INPUT --output-file ABSOLUTE_NEW_PATH`.
This option is not supported on musl, macOS, or Windows. The usual limits
and file-input rules apply. The configured pool home must be a separate,
absent path. Choose an absolute UTF-8 destination with a basename that
starts with an ASCII letter or digit. Control characters, empty path
components (such as repeated or trailing slashes), and `.` or `..`
components are not allowed. The direct parent must be an existing directory,
not a symlink. Use a trusted, stationary local directory with case-sensitive
names and hard-link support; ToyBoxes does not verify all ancestors or
filesystem properties. Do not configure a pool home in that directory with
a basename starting with `.toyboxes-output-`, the reserved staging prefix.

An occupied destination returns `E_EXISTS` before the guest runs. After a
successful run with private `output`, ToyBoxes exclusively creates a
same-directory staging file with mode 0600, syncs and closes it, then
publishes the result with a hard link. It does not replace a destination
created in the meantime or fall back to another publication method. This is
not a crash-durability or permission-race guarantee; the directory is not
synced. An exceptional cleanup failure or power loss can leave the staging
file. If cleanup fails after the hard link succeeds, the command can report
`E_IO` even though the destination has already been published.

Do not combine this option with `--json` or another output mode. Success
writes nothing to stdout; check the exit status and the destination bytes.
See [the freezer example](private-output.md#save-a-new-result-file-on-gnulinux).

## Read-only diagnostics

Run `toyboxes doctor` for an explanation of the selected runtime and pool.
Use `toyboxes doctor --json` to read stable diagnostic values from the
JSON response. A successful diagnostic means the report was produced, not
that the pool is usable or that a guest has been tested.

- **Wasm** is built in. The diagnostic does not validate a module or start it.
- **Python** distinguishes the embedded guest from Slim with no override.
  An empty or relative `TOYBOXES_PYTHON` is invalid. Unset it to select
  the embedded guest when available; otherwise use an absolute path to a
  reviewed [offline Python pack](python-pack.md). An absolute override is
  **unverified**, not necessarily missing or broken: the diagnostic does not
  inspect that path, check its checksum or load the file. Normal execution
  checks the override and never silently falls back to either an embedded
  guest or system Python.
- **Pool** reports whether it used the default home or an explicit override.
  `absent` means the selected home or catalog was not found. Check that this
  is the intended home before using `toyboxes init` in a new or empty dedicated
  directory. `present_unverified` means only that catalog file metadata looked
  plausible. It does not check contents, locks or configured capacity.
  `unusable` means the home or catalog failed a metadata check, or the
  metadata was inaccessible. `not_checked` means the override was empty;
  unset it or set it to your intended local home.

The diagnostic never prints local paths, environment values, registrations
or logs. It does not open the pool catalog, acquire locks, recover leases,
write files, measure OS limits or test remote availability. Use a trusted,
private, local pool home as with other commands. To check a manifest without
running it, use `toyboxes check-config FILE.toybox`. For actual configured
capacity and live reservations, explicitly run `toyboxes stats`; like other
normal pool operations, it can recover abandoned leases.

## Manifest

UTF-8 TOML, at most 32 KiB. Only `entry` is required. For example, next
to a compatible `main.wasm`:

```toml
name = "job"
entry = "main.wasm"
runtime = "wasm"
memory = "64MiB"
cpu = "0.25core"
storage = "1MiB"
fuel = 100000000
filesystem = "private"
network = "deny"
restart = "never"

[env]
BATCH = "batch-042"
```

Except for `name`, `entry`, `runtime` and `env` this shows guest defaults.

- `name` defaults to the manifest file stem. Use 1–63 ASCII letters,
  digits, underscores or hyphens; the first character must be alphanumeric.
- `entry` is a local regular file relative to its manifest. Use forward
  slashes; no absolute paths, `..` components, drive letters or symlinks.
  The resolved UTF-8 path must fit 4096 bytes. Direct `run` paths can be
  absolute. A `.wasm` entry implies `wasm`; `.py` implies `python`.
  Explicit runtime and extension must agree.
- `memory` and `storage` take an unsigned integer and one of `B`,
  `KiB`, `MiB`, `GiB`. No spaces, decimals or redundant leading zeros.
  Storage may be `0B`. Memory must cover the module, host allowance,
  Python source when applicable, private storage and minimum page budget.
  See [the exact calculation](isolation.md). These quotas cannot guarantee
  a cap on host process RSS.
- `cpu` accepts `0.001core` through `1core` per guest, with up to three
  fractional digits. `fuel` is a positive integer budget over one run.
  A larger CPU share changes fuel delivery, not the lifetime budget.
  See [scheduling](engine.md) for what counts towards the meter.
- `filesystem` is `private` (one fresh in-memory guest filesystem)
  or `none` (deny file calls). The full configured storage amount counts
  against pool capacity even when files are disabled. For no reservation
  set `storage = "0B"` too. `network` accepts only `deny`, and `restart`
  only `never`. No TCP, UDP, DNS, cross-guest channel, host mounts or
  automatic restarts are available. Unsupported values are errors.
- `env` is an optional table of strings, empty by default. No host
  environment is inherited. Use at most 64 keys matching
  `[A-Za-z_][A-Za-z0-9_]{0,63}`, values of at most 4096 UTF-8 bytes
  without NUL, and 16 KiB total key and value bytes. Managed settings
  are stored in plaintext and a guest can log its inputs. Do not pass
  secrets. Put top-level options before `[env]`.
- Duplicate and unknown fields are errors. For editor tooling, apply the
  [JSON Schema](../schema/toybox.schema.json) to the parsed TOML object.
  Runtime validation also checks file metadata, byte sizes and combined
  limits. The schema alone is insufficient to admit a guest.

### Check a manifest without running it

`toyboxes check-config FILE.toybox` reads up to 32 KiB of manifest TOML and
checks the settings and entry file metadata. Add `--details` after the file
to see the effective settings, including defaults and an inferred runtime.
It does not apply `run` flags.

```sh
toyboxes check-config examples/receipt.toybox --details --json
```

The report describes the manifest, not current resource use. Memory and
storage are configured byte budgets; CPU is a requested share in
millicores. `filesystem = "none"` disables private files but does not
change the configured storage amount. The report omits the sandbox name,
paths, and guest logs. For the environment, it reports the key count but
not the keys or their values.

Checking never reads the guest bytes, verifies a Python runtime, runs code,
or opens the pool. Success does not establish that the guest can run or
that a pool has room for it. Use [`doctor`](#read-only-diagnostics) to see
local runtime selection and pool metadata, or `stats` to inspect a managed
pool's configured capacity and current reservations.

### Check Wasm preparation without running it

```sh
toyboxes check-wasm examples/receipt.toybox
toyboxes check-wasm examples/receipt.toybox --json
```

Use a trusted manifest and entry file. Unlike `check-config`, which
checks settings and entry metadata, `check-wasm` reads the Wasm bytes
under the same size cap as `run`, then uses the normal eager compilation
and module ABI checks. This does real preparation work on the host.
Guest fuel does not meter that work, and success is not a host RAM
guarantee.

The command does not create a Store or an instance, execute a guest,
or open the pool, obtain leases, or recover abandoned jobs. It rejects
non-Wasm manifests after config validation, which may inspect the entry's
metadata. It does not read Python source bytes or select a Python runtime.

Plain success is `Wasm preparation checks passed; guest not instantiated or run`.
A failure retains the applicable error code with a sanitized preparation
message and no `data`. Success does not guarantee admission, safety,
successful instantiation, or runtime I/O behavior. A later `run` or
`start` re-reads the file and makes its own checks.

## JSON

With `--json` the CLI writes one JSON object to stdout. Logs are embedded
as data. Success: `{"ok":true,"data":...}`. Failure:
`{"ok":false,"error":{"code":"...","message":"..."}}`. A failure before
scheduling has no guest reports (`data` is absent). If a scheduled guest
fails, `data` includes the reports and the top-level error is the first
reported guest failure. Dispatch on `code`, not `message`.
Exit 0 means success, 2 is `E_USAGE` and 1 is another failure. OS-level
termination or a broken output stream may prevent a response.

| Command | `data` |
| --- | --- |
| `run`, `start`, `restart` | Array of `{name, fuel_used, logs, error}`. Error is null or `{code,message}`. Match by name, not order. |
| Single-manifest `create`, `update`, `stop`, `remove` | `{action,name}` |
| Multi-manifest `create` | `{created:[name,...]}` in argument order |
| `init`, `resize` | `{memory,storage,cpu}` in bytes, bytes and millicores |
| `stats` | `{capacity,used,running}`; both capacity and used have the init shape |
| `stats --details` | Versioned capacity, reservations and remaining headroom; see below. |
| `doctor` | Versioned, path-free diagnosis; see below. |
| `list` | Array of `{name,entry,runtime,limits,state,fuel_used,error}` |
| `check-config FILE.toybox --details` | Versioned effective settings; see below. |
| `check-wasm FILE.toybox` | `{"schema_version":1,"scope":"wasm_preparation","runtime":"wasm"}` on success only. |
| `check-config FILE.toybox`, `logs`, `--help`, `--version` | String |

### Stats details JSON v1

Use `toyboxes stats --details` to see what remains in the current logical
pool. Add `--json` for the versioned fields below. The ordinary `stats`
output is unchanged.

| Field in `data` | Type or values |
| --- | --- |
| `schema_version` | Integer `1` |
| `capacity`, `used`, `remaining` | Objects with integer `memory` and `storage` in bytes and `cpu` in millicores; remaining is capacity minus used |
| `running` | Number of active reservations, which can include jobs preparing to run or waiting to stop |
| `active_slot_limit` | Maximum number of simultaneous active reservations |
| `remaining_active_slots` | Active slot limit minus running; not room for additional registered entries |

For example, if a 64 MiB pool has 48 MiB reserved, the memory headroom is
16 MiB. A batch requesting 20 MiB cannot fit while that snapshot holds,
even if active slots, CPU and storage are available. When diagnosing
`E_POOL`, check all three resource dimensions and active slots.

The details use the same snapshot and pool lock as ordinary `stats`.
Unlike `doctor`, this command can recover abandoned owners and update pool
state. The result can be stale by the time you act. It does not reserve
capacity, guarantee admission, certify job liveness, or measure OS usage.

### Check-config details JSON v1

`--details` changes only the success payload. Without it, `check-config`
still returns `Configuration valid; guest not loaded`. Invalid manifests
use the ordinary error envelope, with no details payload.

| Field in `data` | Type or values |
| --- | --- |
| `schema_version` | Integer `1` |
| `scope` | `manifest_and_entry_metadata` |
| `runtime_verified` | Boolean `false`; no runtime was loaded or checked |
| `runtime` | `wasm` or `python` |
| `limits.memory`, `limits.storage` | Integers in bytes |
| `limits.cpu` | Integer in millicores |
| `fuel` | Positive integer lifetime fuel budget, not time |
| `filesystem` | `private` or `none` |
| `network`, `restart` | `deny` and `never`, respectively |
| `env_key_count` | Integer number of manifest environment keys |

### Doctor JSON v1

This is a separate report; diagnostic states do not change the normal
success envelope or exit status.

| Field in `data` | Type or values |
| --- | --- |
| `schema_version` | Integer `1` |
| `version` | ToyBoxes version string |
| `wasm.mode` | `builtin` |
| `python.embedded` | Boolean: the build includes the interpreter |
| `python.override_state` | `unset`, `empty`, `relative`, `absolute_unverified` |
| `python.selected` | `embedded`, `unavailable`, `override_invalid`, `override_unverified` |
| `pool.home_source` | `default`, `override`, `empty_override` |
| `pool.status` | `absent`, `present_unverified`, `unusable`, `not_checked` |

The log limit is 64 KiB of guest bytes before lossy UTF-8 conversion.
Human output escapes control characters except newline and tab. Treat
decoded strings as untrusted, including in AI tools. Do not execute them
or interpolate them into a shell.

## Error codes and troubleshooting

| Code | What to check |
| --- | --- |
| `E_USAGE` | Missing, repeated or unknown argument. Run `toyboxes --help`. |
| `E_CONFIG` | TOML syntax, field types, policy values, paths, units or combined guest limits. |
| `E_NAME` | Sandbox name format, including a default name derived from the filename. |
| `E_IO` | Input or state permissions, supported local locking, symlinks, or a changed file. |
| `E_SIZE` | File, module, source, registration or catalog size. |
| `E_NOT_FOUND` | Missing pool, registration or private file. Check the current home. |
| `E_EXISTS` | A pool or registration already exists, or the output destination is occupied. Choose a new output filename; for registrations, inspect `list`. |
| `E_BUSY` | Active job, conflicting request or lock timeout. Check `list` and `stats`. |
| `E_STATE` | Invalid catalog or internal state. Preserve the home for diagnosis; do not edit it in place. |
| `E_POOL` | The requested logical reservations cannot be admitted. When known, the message identifies the [configured ceiling](pool-diagnostics.md): one blocking dimension or the active-job limit. |
| `E_MEMORY` | Guest allocation or host buffer failed. Check memory headroom and linear-memory cap. |
| `E_PYTHON_RUNTIME` | Missing or unusable guest runtime. See [Python options](languages.md). |
| `E_SOURCE` | Python input must be UTF-8 without NUL. |
| `E_MODULE` | Unsupported or invalid Wasm, including forbidden features. |
| `E_IMPORT` | Unknown guest import, namespace, count or function signature. |
| `E_ENTRY` | Missing or invalid `_start` or required exported `memory`. |
| `E_INSTANTIATE` | Instantiation failed; check initial memory, table and data requirements. |
| `E_FUEL` | Lifetime budget ran out. Review guest work before changing the budget. |
| `E_QUANTUM` | A single operation requires more than the maximum turn budget. |
| `E_TRAP` | Guest trapped. Review the corresponding report and logs. |
| `E_STOPPED` | Scheduler cancelled the guest. Check stop requests and home access. |
| `E_INTERRUPTED` | Execution owner exited before reporting. Inspect status before restarting. |
| `E_ENGINE` | Interpreter or scheduling invariant failed. Preserve a minimal reproduction. |
| `E_DENIED`, `E_PATH`, `E_QUOTA` | SDK private-file denial, invalid path or quota. Guest calls receive [numeric ABI results](engine.md). |
