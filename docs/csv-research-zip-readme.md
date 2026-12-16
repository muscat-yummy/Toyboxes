# ToyBoxes PocketPy CSV research r1

This archive contains an optional, experimental WebAssembly guest for
an existing compatible ToyBoxes CLI, including Slim. It contains no
CLI or installer and does not replace Pack 1, the built-in guest or
any default. Use only copies obtained from a trusted project checkpoint.

## Try it without installing anything

1. Verify the ZIP against the SHA-256 published at the trusted
   checkpoint. With the ZIP and its sidecar in the same directory,
   use `sha256sum -c ToyBoxes-PocketPy-CSV-research-r1.zip.sha256` on
   Linux, or compare PowerShell `Get-FileHash -Algorithm SHA256` with
   the published digest. A matching checksum alone does not authenticate
   its source.
2. Extract into a new folder and open a shell in its single
   `ToyBoxes-PocketPy-CSV-research-r1` directory. The internal
   `SHA256SUMS` lists the exact contents except itself.
3. Point `TOYBOXES_PYTHON` at the absolute path to the extracted
   `pocketpy.wasm` for the test invocation. Do not point it at a
   system Python executable or add it to a global profile.

For POSIX shells, replace the CLI path below with your existing
ToyBoxes executable:

```sh
pack="$(pwd -P)"
cli=/absolute/path/to/toyboxes
home="$pack/.csv-research-home"
if test -e "$home" || test -L "$home"; then
  printf '%s\n' 'Choose a fresh example home.'
else
  TOYBOXES_HOME="$home" TOYBOXES_PYTHON="$pack/pocketpy.wasm" \
    "$cli" run "$pack/examples/csv-sum-100.toybox"
fi
```

For PowerShell, use the existing absolute path to `toyboxes.exe`:

```powershell
$pack = (Get-Location).Path
$cli = 'C:\path\to\toyboxes.exe'
$exampleHome = Join-Path $pack '.csv-research-home'
if (Test-Path -LiteralPath $exampleHome) { throw 'Choose a fresh example home' }
$oldGuest = $env:TOYBOXES_PYTHON
$oldHome = $env:TOYBOXES_HOME
try {
    $env:TOYBOXES_PYTHON = Join-Path $pack 'pocketpy.wasm'
    $env:TOYBOXES_HOME = $exampleHome
    & $cli run (Join-Path $pack 'examples\csv-sum-100.toybox')
} finally {
    $env:TOYBOXES_PYTHON = $oldGuest
    $env:TOYBOXES_HOME = $oldHome
}
```

The 100-row sample runs the measured `import csv` reader and checks
only the count and sum. It leaves the normal fuel limit in place and
should print `count=100;sum=1954`. This result does not cover every
100-row workload: the heavier checksum fixture still exhausted the
default fuel allowance in the research comparison.

To try the original three-row example, change the manifest argument
to `examples/csv-report.toybox`. It prints:

```text
West, shed: 27 C
北口: 33 C
Greenhouse: 29 C
```

Neither example needs a pool or reads a host CSV file. Slim still has
no embedded Python when the external guest path is unset. This is a
PocketPy subset, not CPython or a way to install pip packages. It does
not enable networking or grant new host capabilities. The CLI checks
the selected guest at execution; it does not read this archive's
manifest or verify its checksums for you.

## Build and notices

`BUILD.json` records the exact Wasm, source, compiler inputs and the
two byte-identical candidate builds. `RESEARCH.json` identifies the
artifact and the build record. See the [pinned source checkpoint](https://github.com/muscat-yummy/Toyboxes/tree/3e9745ccbd1eafa98c822d74c005dce4288e2d0a). `LICENSE` is ToyBoxes' MIT license;
the ten linked-component notices in `licenses/` are unchanged.
