# Summarize a freezer log from an explicit file

The [freezer example](../examples/python/freezer-summary.py) counts readings
warmer than −18 °C and reports the minimum, maximum and sum. It accepts
1–48 signed little-endian 16-bit measurements in tenths of a degree Celsius,
from −50.0 to 25.0 °C. There is no header. Missing, malformed or out-of-range
input fails before a summary is printed.

## Linux x86-64 and macOS arm64 (Apple Silicon)

Use a trusted source checkout and a matching checked Default build available
as `toyboxes`. These files come from the checkout; do not assume a stock ZIP
includes them. Use a regular file in a trusted local directory, with no
symlink at the final path component. Keep the file and its path unchanged
during the run. Create a small synthetic input and run:

~~~sh
work="$(mktemp -d)"
python3 -c 'import struct, sys; open(sys.argv[1], "xb").write(struct.pack("<6h", -200, -195, -175, -160, -181, -182))' "$work/readings.bin"
TOYBOXES_HOME="$work/unused-pool" toyboxes run examples/python/freezer-summary.toybox --input-file "$work/readings.bin"
~~~

The optional host Python command only creates sample bytes and needs no
third-party modules. If you already have a file in this format, specify
its path instead. The guest is given a private copy under the name
`input`, not the host filename or access to the containing directory.
Its manifest enables private storage only and denies network access.
The sample uses an absent pool path so it does not use an existing pool.

Expected output:

~~~json
{"samples":6,"warm_samples":2,"min_tenths":-200,"max_tenths":-160,"sum_tenths":-1093}
~~~

## Windows x64 (MSVC)

Use a trusted source checkout and the matching Default Windows x64 executable.
The commands below are for a local NTFS volume. Put the checkout, executable
and scratch directory on ordinary drive-letter paths, such as `C:\work\Toyboxes`.
Use a local `%TEMP%` directory that you own, on a direct drive mapping.
Do not use UNC paths, devices, alternate data streams, extended or relative
paths, drive aliases such as SUBST, reparse points, or cloud placeholders
for the input. Keep the file and its path unchanged during the run.

Open a new PowerShell, change to the checkout root, then run the block below.
Set `$exe` to the absolute path of your trusted executable before running it.
The block uses PowerShell and .NET to create the same 12 sample bytes;
it needs neither host Python nor Rust once the executable is available.

~~~powershell
& {
    $ErrorActionPreference = 'Stop'
    $exe = 'C:\work\Toyboxes\target\release\toyboxes.exe'
    $recipe = Join-Path (Get-Location).ProviderPath 'examples\python\freezer-summary.toybox'
    $work = Join-Path $env:TEMP ('ToyBoxes-file-input-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    $inputFile = Join-Path $work 'readings.bin'
    [IO.File]::WriteAllBytes($inputFile, [byte[]](0x38,0xff,0x3d,0xff,0x51,0xff,0x60,0xff,0x4b,0xff,0x4a,0xff))
    $env:TOYBOXES_HOME = Join-Path $work 'unused-pool'
    Remove-Item Env:TOYBOXES_PYTHON -ErrorAction SilentlyContinue
    & $exe run $recipe --input-file $inputFile
    if ($LASTEXITCODE -ne 0) { throw 'ToyBoxes did not complete successfully.' }
}
~~~

The expected JSON is the same as above. The command does not
use your existing pool; close the dedicated PowerShell when done to discard
the temporary environment settings. It reads only the explicit input file
through this option; it grants the guest no host directory or network access.

This walkthrough targets the Windows x64 MSVC build. It is not a statement of
physical Windows 11 testing or Windows process-level resource limits.
