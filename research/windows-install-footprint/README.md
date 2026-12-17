# Windows x64: bundled Default or Slim plus PocketPy?

For these exact archives, **use Default for a fresh setup that needs Python**. It is one package and its fully extracted files total 38,994 bytes less than Slim plus Pack 1 (about 1%). **Use Slim alone for Wasm-only**. If Slim is already installed and you want the separately pinned interpreter, adding Pack 1 avoids replacing the host; keep the two package folders intact and set `TOYBOXES_PYTHON` to the absolute path to the verified `pocketpy.wasm`. See the [exact detached PowerShell example](../windows-detached-pack/README.md). This is a choice about these package bytes, not RAM or speed.

| Distribution | Canonical ZIP bytes | Regular files | Sum of file contents |
| --- | ---: | ---: | ---: |
| Windows x64 Default | 3,853,614 | 83 | 3,835,624 B |
| Windows x64 Slim alone | 3,482,729 | 83 | 3,463,909 B |
| Original detached PocketPy Pack 1 alone (add-on) | 413,999 | 19 | 410,709 B |
| Windows x64 Slim + Pack 1, two complete folders | 3,896,728 | 102 | 3,874,618 B |

These totals count every shipped regular file, including notices, examples, and metadata; they do not count retained ZIPs, directories, NTFS clusters, filesystem metadata, marking, or possible compression. Slim and Pack share 11 byte-identical license pairs, totaling 33,634 bytes in each set. The unmodified totals count both copies. The four copied Python examples and the Pack guide match their corresponding Windows copies after CRLF-to-LF conversion only; they are not byte-identical duplicates. No files were normalized or dropped.

The canonical ZIP column is not the Actions-wrapper transfer size. The single Windows artifact wrapper contains **both** native variants and is 7,337,895 bytes either way. The optional Pack 1 Actions wrapper is a further 414,451 bytes. Don't subtract the inner ZIP sizes to estimate the change in an Actions download.

## What actually ran before this study

- [Producer Windows job](https://github.com/muscat-yummy/Toyboxes/actions/runs/49983045533/job/154071746799) used the exact native archives at source `9ccf4a2c2d19941fb60e67e926baffef5f2c81a8`. Default's packaged smoke asserts the bundled private report's `Above 34 : [37]\n` log, separately from the standalone Python example; it does not assert that report's fuel. Slim's packaged smoke verifies Wasm and the expected Python refusal without the override. [Exact smoke source](https://github.com/muscat-yummy/Toyboxes/blob/9ccf4a2c2d19941fb60e67e926baffef5f2c81a8/scripts/smoke-package.py).
- [Independent native detached review](https://github.com/muscat-yummy/Toyboxes/actions/runs/50020296130/job/154191746550) paired this exact Slim PE and original Pack 1. Its own LF fixture produced the same report log and 15,560,953 fuel, with no host report or pool files. That fuel witness does not apply to Default. The Windows packaged report and the Pack preserve different raw checkout line endings.
- The exact Pack 1 Wasm byte sequence appears once in the Default PE and not in Slim. This is a static byte check, not a new execution result. This study executed **nothing** from the archives and did not repeat either prior run. No process-memory numbers were collected. Microsoft documents the [process-memory counters](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters_ex) and [query rights](https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-getprocessmemoryinfo), but those pages do not promise retrieval of the lifetime peaks from a terminated child. Peak working set and lifetime peak private commit are distinct, neither is an enforcement claim.

## Recompute the file totals

Use the preserved official [Windows artifact 17084148473](https://github.com/muscat-yummy/Toyboxes/actions/runs/49983045533/artifacts/17084148473) and [Pack 1 artifact 17083402548](https://github.com/muscat-yummy/Toyboxes/actions/runs/49983045533/artifacts/17083402548) from the same producer; Actions retention and access apply. The verifier reads these two outer ZIPs, checks exact wrapper, inner and executable hashes, sidecars, ZIP member bounds, types and CRCs, and the Pack index. It prints a [reproducible receipt](receipt.json). It does not extract paths, download anything, or launch binaries.

```sh
python3 research/windows-install-footprint/footprint.py \
  --windows-wrapper /path/to/the/windows-actions-wrapper.zip \
  --pack-wrapper /path/to/the/pack-actions-wrapper.zip
```
