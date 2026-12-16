# First run: GNU/Linux review packages

Use the exact [GNU/Linux Actions artifact](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49784781653/artifacts/16992283448)
at source [9ca14a3](https://github.com/muscat-yummy/ToyBoxes/commit/9ca14a3a087a03ce64ef77ef5684b0d210e29fc1), or the
separate reviewer transport. The Actions artifact is subject to its
[run's](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49784781653)
retention and download access. This is not a GitHub Release. Match the
target and hashes below, not just the alpha version label.

| Exact artifact | SHA-256 |
| --- | --- |
| Original Actions wrapper (8,029,461 bytes) | `88d35d1abad576da24a7fcb73de89a2582ef64dfa4bca221aa435eddc9175bd1` |
| GNU x86-64 Default inner ZIP | `d3f4d15a7e15ad201d2d821fde483d55474124bd3273c7e44647986daf561cbb` |
| GNU x86-64 Slim inner ZIP | `ed36442a38877f09b86b739a0f117adcc0646dda21105c5320011fa77bd5c79b` |

The exact artifact expires 2026-12-30 11:24:57 UTC if its retention
is not changed. The reviewer transport contains only those two
unmodified inner ZIPs, their original sidecars and two small provenance
files. Its adjacent checksum is for the transport, not the Actions
wrapper. Inside each package, `PACKAGE.json` independently identifies the
executable. Sidecars check the bytes against known digests; they are
not signatures.

## Choose one variant and try it

- **Default:** built-in Wasm and the limited embedded PocketPy runtime.
- **Slim:** the same built-in Wasm surface, no bundled Python runtime.

Verify the selected inner ZIP using its adjacent `.zip.sha256` with
`sha256sum -c` from the directory containing both. Unzip into a new
private directory; enter the extracted package folder. Use compatible
GNU/Linux x86-64, not macOS, Windows or a musl-only userspace.

```sh
./bin/toyboxes --version
./bin/toyboxes doctor --json
./bin/toyboxes check-config examples/hello.toybox --details --json
```

If extraction dropped Unix executable permissions, restore only that
file with `chmod u+x ./bin/toyboxes`. These diagnostic commands do not
launch a guest. Use the existing `--help` and included guides before
initializing a pool or running an entry.

## Limits checklist

- `doctor` reports selected capabilities and metadata, not runnable
  readiness. It does not open the catalog, repair it or open an
  explicit Python override. An override cannot be deemed compatible
  from this command.
- `check-config --details` shows validated manifest settings and entry
  metadata, not successful compilation or admission. It does not read
  guest bytes. Memory/storage/CPU are configured logical settings;
  fuel is an abstract unit, not execution time. Use an explicit
  `stats` command only when you want normal live pool inspection.
- A review run on Linux does not prove portability of these GNU
  bytes or limits on a server. The original GNU packaging job did
  ordinary package smoke and preparation retry, without an added
  address-space limit. Named hosted source tests are separate from
  extracted-provenance tests. Keep package/session evidence separate.
- PocketPy compatibility is deliberately limited. No claim of
  arbitrary CPython packages, host stdin, network or provider access.
  This source checkpoint does not replace the static musl package
  or declare a release, package signatures, or stability for all workloads.

## Exact review results

The reviewer transport `ToyBoxes-GNU-review-9ca14a3.zip` is 8,026,198
bytes and contains six stored files. Its SHA-256 is
`19f63d5c0a41791b242815e40feda84a79a524fb35760512f1ece637def59c0e`.
The [machine-readable receipt](../research/gnu-download-review/receipt.json)
records the exact outer, inner and executable pins.

Locally, under a 128 MiB virtual address-space cap per unprivileged child
on Linux x86-64, the actual two extracted GNU executables both ran
`doctor --json` and `check-config examples/hello.toybox --details --json`.
No pool directory was created and no guest executed. The Default selected
embedded PocketPy; Slim reported it unavailable without an override.
Both reported the example's 8 MiB memory, 32 KiB storage, 125 millicores
and 100,000 fuel, with filesystem access off, `runtime_verified: false`,
and unchanged legacy `check-config` output. The cap is an external
test limit, not measured usage or a whole-host resource promise.

[Hosted GNU packaging](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49784781653/job/153378520663)
separately passed its normal and missing-input recovery smokes. Exact
hosted source tests named the three manifest-details checks on
[Ubuntu](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49784781653/job/153376894182),
[Windows](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49784781653/job/153376894433),
and [macOS](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49784781653/job/153376893981);
the [Linux MSRV Review](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49784781653/job/153376893436)
also ran the three in Slim. This is not execution of the new
Windows or macOS archive diagnostics. The reviewer transport
contains no Windows or macOS executables.

To reproduce the reviewer transport without rebuilding either inner ZIP,
use a verified copy of the GitHub wrapper and a new output directory:

```sh
python3 scripts/package-gnu-review.py \
  --github-artifact /path/to/official-actions-wrapper.zip \
  --output-dir /new/review-transport
```

This test helper is for nonroot Linux with Python and local ELF inspection
tools. These are not new dependencies of the ToyBoxes CLI.
