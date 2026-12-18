# Portable archive verification

This review covers the compiler-free runtime path of a locally built archive.
It is not a platform-support guarantee, a signed release, or a test on a
hosting provider. See [installation](install.md) for actual commands and
[security assumptions](../SECURITY.md) for runtime boundaries.

The independent source-tree checker (`scripts/smoke-package.py`) compares the exact
ZIP and binary hashes with their sidecar and package metadata. It checks
the archive's single root, portable names and file kinds, and bounds member
counts plus expanded bytes before copying files into a private temporary
directory. It neither restores archived ownership nor executes directly
from the build tree. Only run this checker on a trusted build: an unsigned
checksum detects alteration but does not authenticate a publisher.

The checker starts the extracted **native CLI by absolute path**, with a
fresh current directory, a private pool path, a sanitized environment, and
a PATH pointing at an empty directory. It runs the bundled Wasm example,
the selected Python variant, and a managed two-guest batch across separate
process invocations. It compares logs, restarts a guest, and verifies that
all allocations and registrations have been cleared. The default package
must execute the included Python examples, including the CSV sample. On
GNU Linux x86-64, Apple Silicon macOS, and Windows x64 MSVC, it also
checks the exact four freezer files and runs both bundled inputs with
an absent pool. The slim package omits those four files and must deny Python with `E_PYTHON_RUNTIME` rather than select a
host interpreter. Python is used only for packaging and the test harness,
not as part of the CLI launch or guest fallback.

The GNU Linux test inspects the ELF loader and needed libraries without
starting a loader for inspection. It rejects unexpected shared libraries
or embedded library search paths. A compatible native OS and system
libraries are still necessary; the ZIP is not a container or a virtual
machine. Native execution, not header parsing, demonstrates compatibility
with a particular host.

The source-tree tests (`scripts/test_package_smoke.py`) cover valid staged
extraction, corrupt checksums, nonportable names, expanded-size limits, and
the freezer sample inventory by target and variant. The invalid metadata
fixtures are never executed.

## Observed results

The GNU Linux x86-64 candidate binaries passed native archive smoke tests
on Debian 13 with glibc 2.41 and Rust 1.100.1:

| Variant | Native CLI bytes | Verified guest behavior |
| --- | ---: | --- |
| Default | 2,317,576 | Wasm greeting, standalone PocketPy, private-file report and CSV with quoted and Japanese fields |
| Slim | 1,946,856 | Wasm greeting and explicit refusal of Python without an interpreter override |

Both binaries used `/lib64/ld-linux-x86-64.so.2`. Their direct ELF
dependencies were `libc.so.6` and `libgcc_s.so.1`; the highest glibc symbol
version observed by `readelf --version-info` was `GLIBC_2.34`.
This is an observation for these build inputs, not proof of execution on
every earlier GNU/Linux distribution. Both archives included their Rust
toolchain notice inventory and the interpreter and Cargo dependency notices.

Native Windows and macOS archives were **not** built or run here. CI is
configured for Windows Server 2022 x64, macOS 15 Apple Silicon and Ubuntu
22.04 x86-64 as separate candidate build hosts. That does not establish
installability on Intel Macs, non-glibc Linux, older OS releases, Altare,
or devices subject to OS signing/quarantine restrictions.

## Repeat on the target machine

Use a fresh package output location. This verification is for source builds
or for trusted CI artifacts; users do not need Python to start the CLI.

```sh
python3 scripts/test_package_smoke.py
python3 scripts/smoke-package.py dist/default/ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-gnu.zip
python3 scripts/smoke-package.py dist/slim/ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-gnu-slim.zip --python-runtime none
```

Substitute the real target for Windows or macOS. The source repository's
`.github/workflows/ci.yml` package job is configured to build and run the checker
on the target operating system before uploading workflow artifacts.
Configuration is not evidence that a workflow has run. The workflow does
not publish a GitHub Release.
