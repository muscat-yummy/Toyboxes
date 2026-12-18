# Summarize a freezer log from an explicit file

The [freezer example](../examples/python/freezer-summary.py) counts readings
warmer than −18 °C and reports the minimum, maximum and sum. Its input is
1–48 signed little-endian 16-bit measurements in tenths of a degree Celsius,
from −50.0 to 25.0 °C, with no header. Missing, malformed or out-of-range
input fails without a summary.

Use a current **Default** ZIP for GNU Linux x86-64, Apple Silicon macOS,
or Windows x64 (MSVC) that includes `examples/python/freezer-summary.toybox`
and `freezer-a.bin` / `freezer-b.bin` alongside it. Slim and older ZIPs omit
these files. [Verify and extract the archive](install.md#extract-and-run)
before running the sample. No source checkout, host Python, Rust or network
is needed. From a trusted source checkout, the same four files are under
`examples/python`; use the path to your own compatible Default executable.

The input must be a trusted regular local file. The guest sees a copy
named `input`, not the host path, and has no access to the source directory.
Keep the file and its path unchanged during the run. The commands below
select the embedded interpreter and a fresh absent pool path rather than
using your existing pool.

## GNU Linux x86-64 and macOS arm64

In the extracted directory with `bin` and `examples`, use a POSIX shell.
Use a local trusted scratch directory and a regular input whose final
path component is not a symlink.

~~~sh
(
    set -e
    unset TOYBOXES_PYTHON
    work=$(mktemp -d)
    export TOYBOXES_HOME="$work/unused-pool"
    ./bin/toyboxes run examples/python/freezer-summary.toybox --input-file examples/python/freezer-a.bin
    ./bin/toyboxes run examples/python/freezer-summary.toybox --input-file examples/python/freezer-b.bin
)
~~~

## Windows x64 (MSVC)

Extract to an ordinary, user-controlled directory on a directly mounted
fixed NTFS volume. Open PowerShell in the extracted directory with `bin`
and `examples`; use a private local `TEMP` directory. The input path must
be [a supported absolute drive-letter path](cli.md#give-a-one-shot-wasm-or-python-guest-one-local-file),
not a network path, alias, reparse point or cloud placeholder. Do not bypass
OS execution warnings or blocks.

~~~powershell
& {
    $ErrorActionPreference = 'Stop'
    $root = (Get-Location).ProviderPath
    $exe = Join-Path $root 'bin\toyboxes.exe'
    $recipe = Join-Path $root 'examples\python\freezer-summary.toybox'
    $work = Join-Path $env:TEMP ('ToyBoxes-file-input-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    $oldHome = [Environment]::GetEnvironmentVariable('TOYBOXES_HOME', 'Process')
    $oldPython = [Environment]::GetEnvironmentVariable('TOYBOXES_PYTHON', 'Process')
    try {
        $env:TOYBOXES_HOME = Join-Path $work 'unused-pool'
        Remove-Item Env:TOYBOXES_PYTHON -ErrorAction SilentlyContinue
        foreach ($name in 'freezer-a.bin', 'freezer-b.bin') {
            $inputFile = Join-Path $root "examples\python\$name"
            & $exe run $recipe --input-file $inputFile
            if ($LASTEXITCODE -ne 0) { throw 'ToyBoxes did not complete successfully.' }
        }
    } finally {
        [Environment]::SetEnvironmentVariable('TOYBOXES_HOME', $oldHome, 'Process')
        [Environment]::SetEnvironmentVariable('TOYBOXES_PYTHON', $oldPython, 'Process')
    }
}
~~~

## Expected output

Each command prints one JSON summary as ordinary guest output. A and B,
respectively:

~~~text
{"samples":6,"warm_samples":2,"min_tenths":-200,"max_tenths":-160,"sum_tenths":-1093}
{"samples":6,"warm_samples":3,"min_tenths":-200,"max_tenths":-160,"sum_tenths":-1081}
~~~

The synthetic files contain `-200, -195, -175, -160, -181`, then `-182`
for A or `-170` for B. The host files stay unchanged and the scratch pool
path stays absent; the temporary parent directory can be discarded. This
example does not use a host directory mount, network, host Python, or a
persistent guest filesystem.
