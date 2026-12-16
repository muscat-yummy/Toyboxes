# ToyBoxes alpha: acceptance map

**Ready to try:** local, operator-controlled Wasm jobs and a documented
Python subset. **Not ready:** general native workloads, mutually hostile
tenants, an unmodified Discord bot, or a claim of compatibility with
Altare or any other constrained hosting service.

## Choose the build

| What you want to do | What to use |
| --- | --- |
| Run the standard alpha on x86-64 GNU Linux, Apple Silicon macOS or x86-64 Windows | Use the matching [portable ZIP](install.md). The default ZIP embeds PocketPy; `-slim` does not. |
| Run Wasm without the GNU/Linux shared-library loader | Use the [static x86-64 Linux Slim ZIP](static-linux.md). The executable is static; the runtime does not install anything. It does not embed Python; the verified [optional Pack 1](python-pack.md) is separate. |
| Embed a pool in a Rust application | Use the [Rust SDK](sdk.md). A separate optional feature can accept one dedicated connection per explicitly connected Wasm job. |
| Run ordinary native applications, pip packages, or an existing `discord.py` bot unchanged | Do not use this alpha for that workload. See [language limits](languages.md) and [compatibility gates](python-acceptance.md). |

For later branch artifacts, use the [exact artifact and test-scope index](review-provenance.md).
Its native SDK report workflow and CLI package jobs test different entry
points. The index also distinguishes the hosted static inner ZIP from the
ones actually run in Alpine userspace.

Builds from the earlier static/portable CI checkpoint are grouped by
target: [GNU Linux x64](https://github.com/muscat-yummy/Toyboxes/actions/runs/49696172120/artifacts/16953161920),
[Windows x64](https://github.com/muscat-yummy/Toyboxes/actions/runs/49696172120/artifacts/16951744289),
[Apple Silicon macOS](https://github.com/muscat-yummy/Toyboxes/actions/runs/49696172120/artifacts/16951833892)
and [static Linux x64 Slim](https://github.com/muscat-yummy/Toyboxes/actions/runs/49696172120/artifacts/16953361398).
Open the GitHub artifact and use the inner ToyBoxes ZIP with its matching
`.zip.sha256` file. GitHub requires sign-in and read access for artifact
downloads. These artifacts expire and are not signed releases. A checksum
checks the downloaded bytes, not their publisher. To build locally after
expiry, use the [source instructions](../README.md#install-and-run).

## Verified checkpoints

| Checkpoint | What was actually run |
| --- | --- |
| [Initial alpha CI](https://github.com/muscat-yummy/Toyboxes/actions/runs/49690377710) | Native Rust tests, doctest and release build on hosted Linux, Windows and macOS. |
| [Connected SDK CI](https://github.com/muscat-yummy/Toyboxes/actions/runs/49691441260) | Additional loopback and default-deny tests on all three hosted platforms. Windows UDP grants are send-only. |
| [Portable packaging CI](https://github.com/muscat-yummy/Toyboxes/actions/runs/49693855401) | GNU x86-64 Linux, x86-64 Windows and arm64 macOS built and exercised default and slim ZIPs after extraction, with no build tools on the CLI's PATH. |
| [Static Slim CI](https://github.com/muscat-yummy/Toyboxes/actions/runs/49696172120) | Static x86-64 Linux archive built and passed exact linkage, notice, extracted runtime and managed stop checks on the hosted Linux runner. |
| [Alpine userspace validation](alpine-review.md) | The exact frozen static ZIP ran in Alpine 3.23.8 userspace on the development host's kernel, as a non-root user with a 128 MiB per-process virtual address-space limit. Two active jobs, duplicate-start refusal, selective stop, abrupt-owner recovery and restart passed. |
| [CPython WASI research](https://github.com/muscat-yummy/Toyboxes/blob/4d440e828b76785d15d2605b97c35f049ea5c5a3/docs/cpython-measurement.md) | The pinned upstream-source build was inspected, not executed. It was over 7 MB even stripped, declared 40 MiB of initial linear memory, and exceeded several independent alpha shape/import limits. It was rejected before guest execution. |

These are separate source and artifact records. Hosted CI does not verify
a user's machine. Alpine userspace acceptance does not test a new kernel
or an actual provider. An Alpine-tested static ZIP also does not imply
that the glibc ZIP works there.

## Requirements and remaining gaps

| Area | Accepted scope | Still open or deliberately excluded |
| --- | --- | --- |
| **Core and licensing** | A Rust workspace exposing the same interpreter through a CLI and an SDK. MIT project code; [locked crate notices](../THIRD_PARTY.md), interpreter notices and [static toolchain notices](static-toolchain.md) are distinct. | No public stable API or release certification. Each newly linked or bundled component needs its own review. |
| **Portability and installation** | Direct execution without Docker, root, administrator permissions, JIT, cgroups, namespaces or cloud services as runtime prerequisites. Tested artifacts above and reproducible build recipes. | No Docker/Altare deployment result, older-kernel promise, or unsupported architecture claim. Bubblewrap is a maintainer test tool, not a runtime dependency. |
| **Execution and scheduling** | Interpreted core Wasm, checked module shape, finite lifetime fuel, resumable weighted turns, prepaid bounded host calls, and cancellation at scheduler boundaries. See [engine](engine.md). | Fuel is not CPU seconds, a cgroup limit or a hard deadline. Preparation/translation and trusted host work are not wholly metered. A new feature cannot claim a hard CPU bound from fuel. |
| **Resource pool** | Checked admission before guest load, aggregate logical reservations and per-guest logical limits. Linear memory and table allocations are limited before growth; leases are released on stop, error or recovery. | Memory accounting is not a process RSS or kernel-memory cap. Measure translation, buffers, allocator overhead and concurrent owners separately from logical reservations. |
| **Filesystem, logs, environment** | Quota-limited private RAM files, path validation without guest-controlled symlinks, explicit environment values, bounded logs, and state separate from the executable. See [isolation](isolation.md). | No persistent guest volumes, arbitrary host mounts, virtual-to-host path mapping or guest-to-guest shared files. Managed catalog and logs are trusted host data. |
| **Networking and IPC** | Default-deny CLI and ordinary SDK. Optional `connected-io`: bounded calls and application bytes on one dedicated host-selected TCP or UDP socket. No automatic grants. See [connected I/O](connected.md). | No declarative network grants, guest connect/bind or DNS, TLS, general async networking, cross-box IPC, or hard kernel queue/wire-byte guarantees. A connected peer can relay bytes; only grant peer authority you intend. |
| **Lifecycle** | `init`, `create`, foreground `start`, `stop`, `restart`, `list`, `stats`, `logs`, `remove`, and one-shot `run`. Local files/locks coordinate CLI processes; stale leases can be reclaimed. See [CLI](cli.md). | No daemon, live log stream, automatic restart policy, remote orchestration or restoration of guest heaps/private files. Restart is a fresh run. |
| **Language runtime** | Optional bundled Wasm PocketPy with useful local scripts and bounded CSV reading. Runtime bytes are checked and reproducible. This is a subset with no native fallback. | Stock CPython WASI did not fit; pip, most external packages, native extensions, TLS/WebSockets and `discord.py` are unsupported. An offline targeted compatibility pack would need separate evidence. |
| **Developer experience** | Strict TOML manifests, schema, `--json`, error reference, [SDK](sdk.md), runnable examples, benchmark procedures, `AGENTS.md`, and [AI reference](../llms.txt). | No daemon API, unattended package installer, or guarantee of stability across alpha revisions. |
| **Security and quality** | Local tests cover valid/rejected calls, admission and rollback, resource limits, separation, optional grants and lifecycle. Exact license/hash and native packaging checks run in CI. | Not a formal audit, process sandbox or sufficient isolation between mutually hostile tenants. Unmeasured environments remain unverified. See [SECURITY.md](../SECURITY.md). |

The [Linux startup and batch measurements](static-measurements.md) compare
specific builds and workloads. A 128 MiB address-space ceiling applied to
each test process is neither a whole-machine memory test nor a provider's
whole-application RAM limit. The 9 MiB CSV example is a logical envelope,
not a CPython memory claim.

## Next acceptance decision

1. **For local evaluation:** use a matching artifact and the supplied
   `hello.wasm`. If trying Python, select a default PocketPy build, not
   the static Slim ZIP. Read the security scope first.
2. **For a new constrained deployment:** use a dedicated test instance
   you control, not an existing bot. Follow [restricted-host acceptance](hosting.md)
   and [static host acceptance](static-host-acceptance.md). Record the
   exact artifact hash, allowed executable and writable paths, 2→1→0
   reservations, abrupt-owner recovery, and the provider's assigned and
   observed memory/CPU. Provider startup and shutdown are a separate test.
3. **For a code merge:** the verified engine, CLI, portable archives and
   additive static/Alpine evidence are reviewable as an **alpha** branch.
   If integrating into the default branch, review the exact diff and run
   all relevant CI on the proposed merge head. Keep the optional SDK
   grant disabled in ordinary builds and keep CPython research separate
   from the runtime. Do not merge or tag automatically from a green
   branch run.
4. **For a stable or production launch:** hold. Close relevant host,
   resource-accounting, hardening and runtime compatibility gaps in the
   [roadmap](../ROADMAP.md). Do not ship an adapter or broaden permissions
   merely to make an example pass.

No third-party hosting account, existing deployment or bot credential is
needed for the local smoke routes above.
