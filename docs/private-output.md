# Convert freezer readings to big-endian bytes

The [Python guest](../examples/python/freezer-big-endian.py) reads six signed
little-endian 16-bit freezer readings from its private file `input`. It
checks their size and range, then writes the same six values in big-endian
order to its private file `output`. The input and output share the existing
4 KiB private storage allowance. The guest has no network permission.

Use a trusted source checkout with a matching `toyboxes` executable and a
compatible PocketPy runtime. The example needs an embedded Default build
or an explicitly configured compatible interpreter; it does not need a
host Python executable. This new recipe is a source example, not a file
bundled in standard ZIPs.

In a POSIX shell, from the checkout root, use a trusted local `TMPDIR`
and an unused pool path:

~~~sh
(
    set -e
    work=$(mktemp -d)
    TOYBOXES_HOME="$work/unused-pool" toyboxes run examples/python/freezer-big-endian.toybox \
        --input-file examples/python/freezer-a.bin --output-stdout > "$work/freezer-a.be"
    od -An -tx1 "$work/freezer-a.be"
)
~~~

The result is exactly 12 bytes:

~~~text
ff 38 ff 3d ff 51 ff 60 ff 4b ff 4a
~~~

The corresponding `freezer-b.bin` result ends in `ff 56` instead of
`ff 4a`. The inputs are not modified. This does not create a managed pool.

On Windows x64 MSVC, the source input still needs a
[supported local absolute path](cli.md#give-a-one-shot-wasm-or-python-guest-one-local-file).
If using PowerShell to redirect the binary stream to a file, use
[PowerShell 7.4 or later](https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_redirection#redirecting-output-from-native-commands)
with native stdout redirection. Do not pipe through a text formatter or
merge stderr with stdout. Use an actual file or pipe, not an interactive
console or an unattached output handle.

A successful CLI exit means it was able to write and flush to stdout as
reported by the host. It does not guarantee that a downstream reader
kept the bytes or that a redirected file is durable. Do not use the
destination after a nonzero exit; host I/O errors can leave a prefix.

## Pass the result to another guest

On Linux x86-64 or Apple Silicon, send the big-endian result directly
to the [second Python guest](../examples/python/freezer-from-big-endian.py).
No intermediate host file is needed. From the trusted checkout root,
with a matching Default build and a trusted local `TMPDIR`, run in Bash:

~~~bash
(
    set -e -o pipefail
    unset TOYBOXES_PYTHON
    work=$(mktemp -d)
    export TOYBOXES_HOME="$work/unused-pool"
    toyboxes run examples/python/freezer-big-endian.toybox \
        --input-file examples/python/freezer-a.bin --output-stdout |
    toyboxes run examples/python/freezer-from-big-endian.toybox --input-stdin
)
~~~

Expected summary:

~~~text
{"samples":6,"warm_samples":2,"min_tenths":-200,"max_tenths":-160,"sum_tenths":-1093}
~~~

The first command writes only binary stdout. The second waits for EOF,
then runs on its own private copy and prints a normal report. Each has
its own guest storage and fuel. Neither guest sees a host stream or
owns the other guest's state. Check the pipeline status before using
the summary: `pipefail` makes a failure in either command nonzero.
A downstream ToyBoxes process cannot report the upstream exit status
on its own. Keep the writer finite; there is no EOF wait timeout.
`--input-stdin` is not available on Windows.

## Read Base64 output in PowerShell

Use `--output-base64 --json` when a text channel is easier to handle
than raw bytes. This does not enable raw stdin on Windows or change the
rules for raw stdout redirection. Use the trusted source checkout,
matching Windows x64 Default executable, and local path restrictions
above. From the checkout root, set `$exe` to the trusted executable's
absolute path. Use a private `TEMP` directory on a local fixed volume.

~~~powershell
& {
    $ErrorActionPreference = 'Stop'
    $exe = 'C:\work\Toyboxes\target\release\toyboxes.exe'
    $root = (Get-Location).ProviderPath
    $recipe = Join-Path $root 'examples\python\freezer-big-endian.toybox'
    $inputFile = Join-Path $root 'examples\python\freezer-a.bin'
    $work = Join-Path $env:TEMP ('ToyBoxes-base64-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    $oldHome = [Environment]::GetEnvironmentVariable('TOYBOXES_HOME', 'Process')
    $oldPython = [Environment]::GetEnvironmentVariable('TOYBOXES_PYTHON', 'Process')
    try {
        $env:TOYBOXES_HOME = Join-Path $work 'unused-pool'
        Remove-Item Env:TOYBOXES_PYTHON -ErrorAction SilentlyContinue
        $raw = & $exe run $recipe --input-file $inputFile --output-base64 --json
        if ($LASTEXITCODE -ne 0) { throw 'ToyBoxes did not complete successfully.' }
        $reply = ($raw -join "`n") | ConvertFrom-Json
        $d = $reply.data
        if ($reply.ok -ne $true -or $null -eq $d -or $d.schema_version -ne 1 -or
            $d.encoding -cne 'base64' -or $d.content -isnot [string] -or
            ($d.byte_length -isnot [int] -and $d.byte_length -isnot [long]) -or
            $d.byte_length -ne 12) {
            throw 'Unexpected ToyBoxes response.'
        }
        $bytes = [Convert]::FromBase64String($d.content)
        if ($bytes.Length -ne $d.byte_length) { throw 'Decoded length differs.' }
        [BitConverter]::ToString($bytes)
    } finally {
        [Environment]::SetEnvironmentVariable('TOYBOXES_HOME', $oldHome, 'Process')
        [Environment]::SetEnvironmentVariable('TOYBOXES_PYTHON', $oldPython, 'Process')
    }
}
~~~

Expected display: `FF-38-FF-3D-FF-51-FF-60-FF-4B-FF-4A`. The example
decodes with [.NET's FromBase64String](https://learn.microsoft.com/en-us/dotnet/api/system.convert.frombase64string)
and displays the bytes; it does not write a host output file. This is a
PowerShell recipe, not a claim of testing on physical Windows hardware.

## Save a new result file on GNU/Linux

On GNU/Linux x86-64 (not musl), use `--output-file` to save the binary result
to a new absolute path. Unlike shell `>`, which opens the destination before
ToyBoxes starts, this option publishes private `output` only after the guest
succeeds. It leaves an existing destination alone, including one created while
the guest is running. Use an existing, trusted, stationary local directory with
case-sensitive names and hard-link support. See the [CLI reference](cli.md#save-private-output-to-a-new-file)
for the publication limits.

From a trusted checkout with a GNU/Linux Default build on PATH:

```sh
work=$(mktemp -d /tmp/toyboxes-export.XXXXXXXX) &&
env -u TOYBOXES_PYTHON TOYBOXES_HOME="$work/absent-pool" \
    toyboxes run examples/python/freezer-big-endian.toybox \
    --input-file examples/python/freezer-a.bin --output-file "$work/freezer-a.be" &&
od -An -tx1 "$work/freezer-a.be"
```

Use a separate, absent pool path and a new filename. On success, ToyBoxes
prints nothing; the expected file is 12 bytes, shown by `od` as
`ff 38 ff 3d ff 51 ff 60 ff 4b ff 4a`. Do not add `--json`,
`--output-base64`, or `--output-stdout` to this command.
