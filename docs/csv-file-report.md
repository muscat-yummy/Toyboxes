# Summarize a spreadsheet CSV by spending category

The [spending recipe](../examples/python/spending-summary.py) reads one
local CSV and writes a new CSV with a total and transaction count per
category. The [sample](../examples/python/spending-sample.csv) has CRLF
line endings and Japanese memos with a quoted comma and doubled quotes.
The report does not copy any memo or other input text into its output.

## Input format

- UTF-8 without a BOM, with LF or CRLF and exact header
  `category,amount_yen,memo`. Each physical line is one record. Blank
  lines and quoted fields spanning multiple lines are not supported.
- Categories are `food`, `travel`, and `office`. Amounts are 1–999,999
  whole yen, written with one to six ASCII decimal digits. No sign, decimal
  point, currency symbol or thousands separator.
- The recipe accepts 1–12 transaction rows and at most 1,024 input bytes.
  It uses the [bundled narrow CSV reader](languages.md#read-a-small-csv-export)
  for parsing. Output is generated from fixed ASCII category names and
  bounded integers, not a general CSV writer. The unchanged default fuel
  limit can still stop a more expensive in-bound input.

Use a matching stock **Default** ToyBoxes CLI and a trusted source
checkout containing the recipe and sample. There is no host Python or
package installation. These example files are not in a standard ZIP.
The recipe opts into private files only, with 10 MiB logical memory,
4 KiB shared private storage for input and output, and 250 millicores.
It does not use a managed pool or give the guest a host path or network
access.

## Run from a POSIX shell

On a supported local GNU Linux x86-64 or Apple Silicon macOS build, open
the trusted checkout root. Use a trusted local temporary directory.
Choose the matching `toyboxes` executable on `PATH` or substitute its
absolute path:

~~~sh
(
    set -e
    unset TOYBOXES_PYTHON
    work=$(mktemp -d)
    export TOYBOXES_HOME="$work/unused-pool"
    toyboxes run examples/python/spending-summary.toybox \
        --input-file examples/python/spending-sample.csv --output-stdout \
        > "$work/summary.csv"
    printf '%s\n' "$work/summary.csv"
)
~~~

## Run from PowerShell 7.4 or later

Use the supported Windows x64 MSVC build, a trusted checkout and an
ordinary private directory on a directly mounted fixed NTFS volume. Open
PowerShell in the checkout root and set `$exe` to the absolute path to
your verified Default executable. Use a trusted local `TEMP` directory.
Follow the [Windows input path rules](cli.md#give-a-one-shot-wasm-or-python-guest-one-local-file)
and [binary-preserving native stdout redirection](https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_redirection#redirecting-output-from-native-commands).
No `--input-stdin` is used.

~~~powershell
& {
    $ErrorActionPreference = 'Stop'
    $root = (Get-Location).ProviderPath
    $exe = 'C:\Local\ToyBoxes\bin\toyboxes.exe'
    $recipe = Join-Path $root 'examples\python\spending-summary.toybox'
    $inputFile = Join-Path $root 'examples\python\spending-sample.csv'
    $work = Join-Path $env:TEMP ('ToyBoxes-spending-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    $result = Join-Path $work 'summary.csv'
    $oldHome = [Environment]::GetEnvironmentVariable('TOYBOXES_HOME', 'Process')
    $oldPython = [Environment]::GetEnvironmentVariable('TOYBOXES_PYTHON', 'Process')
    try {
        $env:TOYBOXES_HOME = Join-Path $work 'unused-pool'
        Remove-Item Env:TOYBOXES_PYTHON -ErrorAction SilentlyContinue
        & $exe run $recipe --input-file $inputFile --output-stdout > $result
        if ($LASTEXITCODE -ne 0) { throw 'ToyBoxes did not complete successfully.' }
        $result
    } finally {
        [Environment]::SetEnvironmentVariable('TOYBOXES_HOME', $oldHome, 'Process')
        [Environment]::SetEnvironmentVariable('TOYBOXES_PYTHON', $oldPython, 'Process')
    }
}
~~~

## Result and failure behavior

The sample writes these exact 65 ASCII bytes, with LF line endings and
a final newline:

~~~csv
category,total_yen,entries
food,1550,2
travel,540,1
office,980,1
~~~

The total is 3,070 yen across four transactions. All categories appear
in the same order, even if a category has no transactions. Only use the
new file if ToyBoxes exits successfully. A rejected input does not
export guest bytes, but the shell may already have created the
redirection target and a host I/O failure can leave a partial file.
Never redirect into the input path or another file you want to keep.

This recipe has been run from a stock GNU Linux x86-64 Default archive.
The Windows and macOS commands use existing supported file interfaces,
but this particular recipe has not been run on those systems.
