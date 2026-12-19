# Convert an inventory of sizes to bytes

This source-checkout example reads a short list of file sizes and emits JSON
with byte counts in input order and a total. It does not inspect the files
those sizes describe. The recipe is not included in packaged ZIPs.

Use 1–8 rows and at most 512 ASCII bytes. Each row is `N UNIT` with one
space and a whole number of at most nine digits. Use LF or CRLF; the final
line ending is optional. Units are case-sensitive: `B` means bytes,
`kB` and `MB` use powers of 1,000, and `KiB` and `MiB` use powers of
1,024.

From the checkout root on Linux, use a trusted ToyBoxes Default build with
the bundled Python runtime. Host Python is not needed. Start with an
operator-owned local scratch directory and do not use an existing pool.

```sh
work=$(mktemp -d) &&
env -u TOYBOXES_PYTHON TOYBOXES_HOME="$work/absent-pool" \
  toyboxes run examples/python/size-inventory.toybox \
  --input-file examples/python/size-inventory.txt --output-stdout \
  > "$work/inventory.json" &&
cat "$work/inventory.json"
```

The shell creates the destination even if the command fails; use the JSON
only if ToyBoxes exits successfully. The supplied sample produced:

```json
{"bytes_per_row": [10000000, 4194304, 12000, 8192, 1], "total_bytes": 14214497}
```

Verified once with the existing GNU/Linux x86-64 Default archive from
[run 50431359798](https://github.com/muscat-yummy/Toyboxes/actions/runs/50431359798/artifacts/17285214859),
using its bundled Python guest and the default fuel. An `mB` row after a
valid row and a ninth otherwise valid row each failed without exporting
bytes. Other host platforms were not tested for this example.
