# Static slim: restricted-host checks

The x86-64 Linux musl archive contains a statically linked CLI. It does
not require a glibc loader, a shared C runtime, a compiler or Python to
run the included Wasm programs. It is still a Linux executable: the kernel
must support the CPU architecture, process execution and the application's
file operations. A static build does not grant permissions or remove
hosting constraints.

The archive is the slim variant and has no bundled Python interpreter.
The CLI does not use system Python. An operator can explicitly supply a
compatible, reviewed guest through `TOYBOXES_PYTHON`; normally leave it
unset. Nothing is downloaded on start. See [install and verification](install.md)
and the [linkage and notice record](static-toolchain.md).

## What is checked locally or by CI

1. Inspect the exact binary with `readelf --program-headers --dynamic`.
   Reject an ELF interpreter, a needed shared library or embedded search
   paths. A static PIE may have a dynamic relocation segment without
   using a shared-library loader.
2. Verify both hashes and the notice files in the exact ZIP. The
   [archive checker](../scripts/smoke-package.py) stages a fresh package
   and runs the CLI by absolute path, with empty executable search path
   and no interpreter override. It verifies Wasm output, refusal of an
   unconfigured Python guest, managed creation, batch execution,
   restart and release of reservations. The static workflow also starts
   two counter jobs, stops one while the other still runs, and checks
   reservations fall from two to one to zero. It sets no-new-privileges
   and a 128 MiB `RLIMIT_AS` on each CLI process.
3. Read the [local execution measurements](static-measurements.md) for
   the actual load and elapsed time. Per-process address space, process
   RSS, whole-application memory and logical guest reservations are
   different measures. No-new-privileges is a property of this test,
   not a new ToyBoxes isolation primitive.

A separate [Alpine userspace test](alpine-review.md) ran the exact static
ZIP on Alpine 3.23.8 without glibc, Rust or host Python. It also recovered
the pool after an abrupt exit of its own foreground owner. This is a
same-kernel test with an isolated filesystem, not a provider deployment.
No Altare startup panel, older kernel or network filesystem was tested.

## Accept on a separate host you control

- Check the host is Linux x86-64. Transfer the trusted ZIP (or extract it
  first on another machine) with its notices. Use a directory you can
  write and execute in; a filesystem with `noexec` is not usable for
  the binary. Check the checksum again after transfer. No installer or
  global path changes are necessary. Do not request root to make the
  test pass.
- Start in the directory that contains `bin` and `examples`. Use a new
  writable, local pool directory with locking and rename support.
  Unset any interpreter override, run `./bin/toyboxes --version`, then
  `./bin/toyboxes run examples/hello.wasm --memory 8MiB --storage 0B`.
  Expected output is `Hello, ToyBoxes!`. Record startup exit, output, and
  exact binary hash. A successful launch checks the runtime path, not
  multiple guest lifecycle or resource behavior.
- Follow [the two-terminal managed acceptance](hosting.md), replacing
  each `./toyboxes` command with `./bin/toyboxes`. Confirm that stopping
  one guest leaves the other alive and releases only the first allocation.
  Then stop the rest and confirm all reservations are reclaimed. Verify
  provider Start/Stop/Restart separately only on a dedicated test host.
- Record assigned limits and peak whole-application memory using the
  provider's process view or operator tool. Host totals such as
  `free` may not describe the assigned quota. If an operation is
  unavailable or the provider denies it, report that result and do not
  change permissions or security policy to work around it.

For exit errors, distinguish an OS launch failure, a filesystem or
locking refusal, and a ToyBoxes guest error. Static linking only removes
one potential failure: the missing or incompatible shared C runtime.
