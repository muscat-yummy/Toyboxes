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
