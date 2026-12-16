# Exporting a page break to JSON with PocketPy

A form feed (U+000C) can mark page boundaries in plain-text document
exports. The pinned stock PocketPy encoder writes the Python escape
`\x0c` for a form feed; strict JSON readers require, for example, `\f`.
This research candidate changes only the encoder's form-feed spelling,
including in object keys. It does not change the loader, default
interpreter, bundled pack, runtime options, or host permissions. It
does not provide a general strict JSON encoder or CPython compatibility.

## Rebuild a detached candidate

Use the official archive names and SHA-256 digests in the
[existing runtime build instructions](../../runtimes/python/README.md).
With Python 3.12 or later, from this research checkout:

~~~sh
python3 research/pocketpy-form-feed/rebuild-form-feed.py /path/to/pk.tar.gz /path/to/sdk.tar.gz --out-dir /path/to/new-output
~~~

The recipe uses the pinned toolchain offline, checks the original guest
rebuild and requires two byte-identical candidate builds before writing
a separate guest and build receipt. It does not replace the stock guest.

## Try the reviewed excerpt

Run these commands from the research checkout with a matching GNU/Linux
Slim CLI and a locally built, reviewed candidate guest. See the
[preregistered gate](preregister.md) for prerequisites and scope. Use the
verified digest of the detached candidate, not the stock pack hash.

~~~sh
TOYBOXES_PYTHON="/absolute/path/to/pocketpy-form-feed.wasm" \
  /absolute/path/to/toyboxes run research/pocketpy-form-feed/document.toybox
~~~

The source embeds two short synthetic pages with Unicode, a quotation
and a backslash. It takes no ambient input and requests no file or network
access. It checks that the guest's loader reads back this exact record
before printing it. Expected output is one UTF-8 line:

~~~json
{"text": "水瀬 / Page 1: \"はい\"\f森下 / Page 2: C:\\notes"}
~~~

The form feed is represented by the two JSON characters `\f`, not a
literal page break in the output. An independent strict reader should
recover the original text. This is a check of one trusted record, not
evidence that the unchanged PocketPy loader accepts all standard JSON
escapes or is suitable for arbitrary untrusted JSON.

## Observed on the exact detached build

Two offline builds matched at 370,722 bytes (153 bytes above stock).
The [build receipt](build-proof.json) identifies the exact sources
and artifacts. The [independent ABI check](abi-proof.json) found the
same five typed ToyBoxes imports, the same two public exports, initial
linear memory and table limits, and no start, custom or WASI sections.

On the exact consolidated GNU/Linux Slim CLI, the candidate passed
strict CPython comparison for the excerpt and a form feed in an
object key. Both candidate records also round-tripped within PocketPy
as known, trusted examples. Ordinary escapes, printable Unicode,
Python repr and the existing private-file report kept identical
output and passed the fuel gate. All ran with the original job
settings and fuel allowance, under an external 128 MiB address-space
ceiling per process. See the [CLI receipt](cli-proof.json) and
[bounded conformance driver](check-conformance.py). Fuel units are not
elapsed time. No latency, other platform, or provider test was run.

## If the application can choose its own format

No interpreter rebuild is needed when both sides can agree to a pages
array. For bounded plain text with no other unsupported controls,
encode a schema such as:

~~~python
record = {"schema_version": 1, "pages": text.split(chr(12))}
~~~

A strict consumer reconstructs the source as
`chr(12).join(record["pages"])`. Keep empty pages, including at either
end, so this changes the representation without dropping page breaks.
This is an application format, not a replacement for `json.dumps`.
The [stock example](document-pages.py) contains a consecutive and a
trailing page break. Use a copy of the manifest and point its entry to
this file if you want to try the pages-array format.

The [stock CLI receipt](stock-proof.json) records the form-feed
mismatch and the two fixed literal decoder cases. The separate
[stock pages-array receipt](fallback-proof.json) records four pages
(including two empty ones); splitting and joining recovered the exact
synthetic UTF-8 excerpt, with no runtime change. Both checks used the
pinned detached stock guest and the consolidated GNU Slim executable
under an external 128 MiB per-process address-space cap.
