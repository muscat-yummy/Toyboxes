# ToyBoxes PocketPy 2.2.1, detached pack 1

This archive adds a reviewed WebAssembly Python guest to an existing
ToyBoxes Slim CLI. It is optional. The archive alone is not a runnable
program, and does not change the CLI, a catalog or future invocations.
No host Python, compiler, Rust or network service is needed to use the
extracted files with a compatible ToyBoxes CLI.

1. Verify the ZIP against the SHA-256 published with the trusted
   checkpoint. Use `sha256sum -c ToyBoxes-PocketPy-2.2.1-pack1.zip.sha256`,
   `shasum -a 256 -c`, or compare `Get-FileHash -Algorithm SHA256`.
   A checksum provided by an untrusted source is not authentication.
2. Extract into a new directory. Open a shell in the archive's single
   `ToyBoxes-PocketPy-2.2.1-pack1` directory.
3. Select the absolute `pocketpy.wasm` path for the invocation. The CLI
   still validates and meters the actual guest bytes; it does not open
   ZIP files, read pack manifests or verify their digests automatically.

For POSIX shells, replace the CLI path with your existing Slim binary:

```sh
pack="$(pwd -P)"
if test -e "$pack/.toyboxes-example"; then
  printf '%s\n' 'Choose a fresh example home.'
else
  TOYBOXES_HOME="$pack/.toyboxes-example" \
    TOYBOXES_PYTHON="$pack/pocketpy.wasm" \
    /absolute/path/to/bin/toyboxes run "$pack/examples/csv-report.toybox"
fi
```

For PowerShell, replace the CLI path with your existing Slim binary:

```powershell
$pack = (Get-Location).Path
$cli = 'C:\path\to\bin\toyboxes.exe'
$exampleHome = Join-Path $pack '.toyboxes-example'
if (Test-Path -LiteralPath $exampleHome) { throw 'Choose a fresh example home' }
$oldGuest = $env:TOYBOXES_PYTHON
$oldHome = $env:TOYBOXES_HOME
try {
    $env:TOYBOXES_PYTHON = Join-Path $pack 'pocketpy.wasm'
    $env:TOYBOXES_HOME = $exampleHome
    & $cli run (Join-Path $pack 'examples\csv-report.toybox')
} finally {
    $env:TOYBOXES_PYTHON = $oldGuest
    $env:TOYBOXES_HOME = $oldHome
}
```

The CSV example prints:

```text
West, shed: 27 C
北口: 33 C
Greenhouse: 29 C
```

The other sample, `examples/report.toybox`, prints `Above 34 : [37]`
and demonstrates a bounded private virtual file rather than a file in
the host directory. The samples do not create a pool in the fresh
example home. Once you stop selecting the pack, Slim still has no
embedded Python. If an explicit guest path is missing or unusable,
Slim does not fall back to host Python. Providing an external guest
also does not enable embedded-only batch code sharing.

## What these files contain

PocketPy is an intentionally limited subset of Python, with selected
standard-library modules and a small CSV reader. The guest has no
ambient filesystem, socket, TLS, process or package-manager access.
It is not CPython, does not install packages with pip and does not run
discord.py. It does not add any guest grants or override per-job limits.
The environment value selects a guest you trust; select only a reviewed
pack from a trusted source. Never point it at a system Python executable.

`PACK.json` records the guest identity, and `SHA256SUMS` covers the files
in the directory except itself. Neither is a signature. The [pinned
source, adapter recipe and build instructions](https://github.com/muscat-yummy/Toyboxes/tree/4eaecd28c4b6779821faec6cdd874a895fb964b1/runtimes/python)
are in ToyBoxes. The upstream and linked component notices are in
`licenses/`; ToyBoxes' own license is `LICENSE`.
