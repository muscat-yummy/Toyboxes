# Windows x64 Slim: managed first-run check

This branch proposes one Windows check against an existing archive. It
does not rebuild, upload, or publish packages or expand the platform
matrix. The exact integrated Windows walkthrough remains pending until
the dedicated job emits the evidence below.

## Archive identity

Use the Windows x64 MSVC Slim inner ZIP from [artifact 17035630799](https://github.com/muscat-yummy/Toyboxes/actions/runs/49872071993/artifacts/17035630799).
It was built from source commit
`91ba1a6fe556b378fdc8413715296d151cfcf413`.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| GitHub Actions artifact wrapper ZIP | 7,318,637 | `5f090911c49638eb222af0a365815b2fc91c705c17573b9fc33e4f4dfb99e608` |
| `ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc-slim.zip` | 3,473,095 | `edaa40bc1ec79880a19ad4c61b6900f13d384be9a6efccfdadd712fbf8a9f91d` |
| Slim `bin/toyboxes.exe` | 1,584,640 | `3b0bf2697db938ebaf1f33ee9f5b10ca3d29611b02a23466474b88b822d6c18d` |

The [original packaging job](https://github.com/muscat-yummy/Toyboxes/actions/runs/49872071993/job/153689771710)
reported native smoke and preparation-retry success for Default and
Slim. That smoke used a different helper and did not run this full
walkthrough. The wrapper expires on
2026-12-30 at 18:36:17 UTC and may require GitHub access; do not substitute another artifact with
the same version name. Follow the [Windows ZIP instructions](../../docs/install.md)
to check the inner archive and extract it into a new directory.

## Manifest byte check

Static inspection found CRLF line endings in the package's two example
TOML manifests. The original walkthrough helper pinned LF bytes only
and refused these files before running a guest. The updated helper
accepts the pinned LF originals or, for Windows packages, the exact
reviewed CRLF versions of those two manifests. It does not normalize
the files; the copied samples retain their original bytes. The inner
ZIP, Windows executable and Wasm examples were not changed.

## Run the walkthrough

In PowerShell, from the extracted inner package directory (the one
containing `PACKAGE.json`):

~~~powershell
.\bin\toyboxes.exe doctor --json
.\bin\toyboxes.exe check-config examples/receipt.toybox --details --json
~~~

These commands inspect setup and metadata without executing guests.
From this source checkout, use host Python 3.11 or later to run:

~~~powershell
py -3 scripts/managed-first-run.py --package 'C:\path\to\extracted\inner'
~~~

The helper (SHA-256
`1360a5843dd2df6db13dcdfe1c1a030d16bccb51813c3a293ac22b6250626f84`)
makes a temporary owned home and copies the two shipped Wasm
examples into it. It needs no bundled Python or Python guest runtime.
Its four successful lines are:

~~~text
Initial batch: hello 70 fuel; receipt 327 fuel. Pool idle.
Missing receipt: E_IO names receipt; neither guest ran. Logs cleared; pool idle.
One explicit retry: both original results restored. Pool idle.
Private walkthrough files removed.
~~~

The branch check succeeds only when the dedicated job verifies all four
lines and emits `WINDOWS_QUICKSTART_VERIFIED` with the verified hashes.
The original packaging job's green status is not a substitute for that
receipt. The [earlier GNU/Linux walkthrough](../../docs/managed-quickstart.md)
is separate evidence for a different archive and host. This check does
not establish macOS, hosting provider or whole-machine resource limits.

The [independent local receipt](static-proof.json) verifies the exact
archive and the LF/CRLF admission checks without running the PE. It is
not a native Windows walkthrough receipt.
