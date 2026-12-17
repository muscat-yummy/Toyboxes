# Exact Windows Slim + detached PocketPy review

**Native verification is pending.** This source-only review prepares a
single Windows Server 2022 x64 check on already-built, exact artifacts.
A Linux-side inspection checks archive identity, the PE headers and
the input files, not Windows execution. The normal Windows package
log checks the Slim binary without the optional interpreter; the normal
PocketPy pack log has no native Slim runs. Earlier Windows managed
first-run evidence covers Wasm, not this report. See the [frozen scope
and expected acceptance](prereg.md).

## Use the matching downloads

Both original downloads come from
[run 49983045533](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533)
at [exact source 9ccf4a2c](https://github.com/muscat-yummy/ToyBoxes/commit/9ccf4a2c2d19941fb60e67e926baffef5f2c81a8).
These are temporary Actions artifacts, not releases. The Pack 1
download expires first (2026-12-31 05:23:15 UTC); access may require
authentication. Do not infer that an identically named artifact is
equivalent. No substitutes or rebuilds are part of this check.

| Choose these exact inner ZIPs | SHA-256 |
| --- | --- |
| [Windows x64 Slim](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533/artifacts/17084148473), 3,482,729 B, nested in the Windows wrapper | `2b8774e9a07bf84db1c7cf9b2c952a4c3d7055a9132e9f6176109fea87029e82` |
| [PocketPy 2.2.1 Pack 1](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49983045533/artifacts/17083402548), 413,999 B | `3efa5e0ca714d9299453b9ede10b28fa683a614fbfefa353cb375423914526bd` |

Verify and extract into new trusted directories using the
[Windows archive instructions](../../docs/install.md#windows-powershell).
Compare each matching inner ZIP/sidecar; the outer wrappers have
different names, sizes and hashes. A checksum is not publisher
authentication. Keep the original Windows Slim executable and Pack
guest. Neither requires installing host Python to run the report.
The helper used by this native verification is separate.

## Run the sample in a fresh PowerShell

Replace the two placeholder paths with the verified executable and
verified Pack 1 directory. The example uses a disposable local folder
with an absent pool, **not** your normal ToyBoxes state.

```powershell
$cli = 'C:\path\to\verified-slim\bin\toyboxes.exe'
$pack = 'C:\path\to\verified-pack1'
$lab = Join-Path ([IO.Path]::GetTempPath()) ('ToyBoxes review ' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $lab -ErrorAction Stop | Out-Null
Push-Location -LiteralPath $lab -ErrorAction Stop
try {
    $env:TOYBOXES_HOME = Join-Path $lab 'absent-pool'
    $env:TOYBOXES_PYTHON = Join-Path $pack 'pocketpy.wasm'
    & $cli run (Join-Path $pack 'examples\report.toybox') --json
    if ($LASTEXITCODE -ne 0) { throw 'The report did not complete.' }
} finally {
    Pop-Location
    if (-not (Get-ChildItem -LiteralPath $lab -Force -ErrorAction Stop | Select-Object -First 1)) {
        Remove-Item -LiteralPath $lab -ErrorAction Stop
    }
}
```

Close that temporary shell to discard its environment overrides.
The expected result is one `report` with `logs` equal to
`Above 34 : [37]` plus a newline and `fuel_used` equal to 15,560,953.
The report uses a private RAM file, not a host `report.json`. The
unchanged manifest reserves 32 MiB logical memory and 32 KiB private
storage, with the default fuel/CPU, `LIMIT=34` and network denied.
There is no automatic fallback to host Python. The expected Windows
result is not verified until the pinned hosted job actually runs.

## Read the proof

Publish or run only from the dedicated review branch after confirming
both exact artifacts remain available. A correct review needs the
actual checkout SHA and completed native job, the path-free native
result record, and the final `WINDOWS_DETACHED_PACK_VERIFIED` marker
with the resolved review SHA (not the echoed script), both artifact
identities and the exact report evidence. A Rust test, archive build,
static check or green run without that marker does not verify this
pairing. This is not a time or memory observation, a user-PC,
container or provider test, or evidence for CPython, pip, networking
or Discord compatibility.
