# Read a finite input value in a Python guest

Use this standalone recipe when all input is known before a job starts.
It uses the unchanged embedded PocketPy interpreter in the Default
ToyBoxes package. It does **not** add interactive `input()`, a stdin
capability, or a new host API. The existing PocketPy `input()` sends the
optional prompt to the bounded log and receives EOF immediately from
the ToyBoxes callback; it has no host stdin fallback and returns an
empty string rather than raising CPython's `EOFError`.

## Try the sample

Use the two files in this source checkpoint, which are separate from
previously built archives. Run with the bundled Python interpreter
selected (no explicit override):

```sh
toyboxes run examples/python/finite-input.toybox --json
```

The [manifest](../examples/python/finite-input.toybox) supplies one
explicit `INPUT_TEXT` value in `[env]`. The
[script](../examples/python/finite-input.py) reads it once with
`toyboxes.env("INPUT_TEXT")` and reports line and character counts
without echoing the input. The mixed UTF-8 sample is expected to log:

```json
{"lines":4,"blank_lines":1,"characters":6,"max_line_characters":2}
```

Adapt `LineInput.read_line()` in your own guest for independent local
records. It returns a line without its terminator or `None` at EOF.
A real blank line is `""`, not EOF; missing and empty input are both
empty streams. LF and CRLF are supported, bare CR is refused, and an
unterminated final line is returned once. A trailing newline does
not create another blank line. Repeated EOF does not read another
capability. Counts are Unicode code points, not bytes or graphemes.

## Scope and bounds

- The normal manifest parser limits a value to 4,096 UTF-8 bytes and
  disallows NUL. This example independently refuses more than 32
  logical lines before producing a report. Use the helper with that
  explicit bounded value; it is not a separate loader or host limit.
- The sample uses 9 MiB of logical guest memory, 250 millicores,
  zero storage, no filesystem, no network and the existing default
  fuel budget. It does not grant host files, terminals, streaming,
  network or a fallback interpreter. The existing interpreter and
  resource accounting remain unchanged.
- Use ordinary nonsecret data in a trusted local manifest. This is
  not a secrets channel: a manifest, and its stored settings if you
  register it with the managed pool, can contain the supplied value.
- No promise of general CPython compatibility, provider behavior,
  or running unmodified programs that call built-in `input()`.

## Verified behavior on unchanged archived Default

All 13 functional cases passed using the actual
[GNU Default review executable](https://github.com/muscat-yummy/ToyBoxes/commit/3b62f8547a353587269ec3e884d4e3649b4658bf)
(SHA-256 `0e0c1453d9d2a5da06c51104e8541cc20266abc9198f57ea19c1ce8c9efc45fe`),
with the exact already-embedded guest
`f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c`.
The sample logged the output above using 18,707,161 fuel. A 32-line
case and a 4,096-byte Unicode case returned their exact aggregates.
The 4,097-byte case was refused by manifest validation before guest
execution; a bare CR or 33 logical lines was refused by the example.
Blank lines, repeatable EOF and an unterminated final line matched the
recipe. Tests also supplied harmless finite host stdin and an ambient
variable with the same key; the example consumed only its manifest
value. The stock builtin still returned an empty string.

These results are specific to the fixtures and exact local Linux
x86-64 run with an external 128 MiB address-space cap per process.
The 4,096-byte example used 94,038,628 fuel; other allowed inputs may
exhaust fuel. No speed, memory usage, cross-platform or provider
claim. See the [path-free receipt](../research/python-finite-input/receipt.json).
This source sample and test runner are not included in the earlier
review ZIP.

```sh
python3 scripts/check-python-finite-input.py --binary /path/to/exact/toyboxes
```
