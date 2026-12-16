# First managed batch

## Download the matching build

Use a package from commit [04c10110](https://github.com/muscat-yummy/ToyBoxes/commit/04c1011081bc0a1dcd077896f5c360cd15cc5f05), built in [Actions run 49806884714](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49806884714). The earlier GNU review ZIP from `9ca14a3` has the same alpha version label, but it does not identify the failing registration in this exercise.

| Host | Artifact |
| --- | --- |
| x86-64 GNU/Linux | [GNU Linux ZIPs](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49806884714/artifacts/17005291069) |
| x86-64 Linux without glibc | [Static musl Slim ZIP](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49806884714/artifacts/17003174646) |
| Apple Silicon macOS | [Apple Silicon ZIPs](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49806884714/artifacts/17006565118) |
| x86-64 Windows | [Windows MSVC ZIPs](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49806884714/artifacts/17005695107) |

Actions artifacts are time-limited and may require GitHub access. From the
downloaded artifact, choose a matching inner Default or Slim ZIP and its
adjacent checksum. Follow [Install from a ZIP](install.md) to verify it and
extract into a new directory. The two guests in this guide are Wasm and do
not need embedded Python.

In the extracted inner package folder (the folder containing
`PACKAGE.json`, `bin`, and `examples`), try these read-only commands.

**Linux or macOS**

```sh
./bin/toyboxes doctor --json
./bin/toyboxes check-config examples/receipt.toybox --details --json
```

**Windows PowerShell**

```powershell
.\bin\toyboxes.exe doctor --json
.\bin\toyboxes.exe check-config examples/receipt.toybox --details --json
```

`doctor` shows runtime selection and pool metadata. The manifest details
show effective settings and entry metadata. Neither command executes a
guest or checks whether a pool will admit it. If the artifact is no longer
available, see the [build-from-source instructions](install.md#create-a-package-from-source)
for packaging that exact source commit on your host.

## Run a disposable exercise

From the source checkout containing this guide, use Python 3.11+ to run
the helper. Pass the extracted **inner package folder**, not the ZIP or
its outer Actions download wrapper. The helper is in the source checkout;
it is not in the already-built ZIP. Python is used by the helper only.
The ToyBoxes executable and its Wasm guests do not need host Python.

```sh
python3 scripts/managed-first-run.py --package /path/to/extracted/inner-package
```

On Windows, use an installed Python 3.11 or newer. With the Python launcher:

```powershell
py -3 scripts/managed-first-run.py --package 'C:\path\to\extracted\inner-package'
```

The helper opens a fresh temporary local pool and copies the included
`hello` and `receipt` manifests and Wasm files. It does not touch your
normal pool or change the installed package.

1. **Start both guests.** Expect `Hello, ToyBoxes!` (70 fuel) and
   `batch-042` (327 fuel). The receipt guest uses its own temporary
   in-memory filesystem. This does not grant access to host files.
2. **Check a missing input.** The helper moves only the copied receipt
   input aside and starts the same two names. Expect exit 1 with
   `E_IO` naming `receipt`. No guest ran, so there are no execution
   reports. Both rows show zero fuel and empty logs; the failed attempt
   replaces the prior logs for these disposable registrations. The pool
   returns to zero active reservations.
3. **Restore and retry once.** The helper puts the same bytes back and
   explicitly starts both names again. It checks both original results,
   zero remaining reservations, and cleans up the temporary files.

The lab pool is configured for 128 MiB memory, 64 KiB storage and
500 millicores. The jobs request 72 MiB, 36 KiB and 375 millicores in
total. These are logical reservations, not measurements of host use.
See the [CLI reference](cli.md#one-shot-and-managed-runs) to run the
commands manually. The named error does not establish whether later
inputs would have passed.

The exercise passed locally on the x86-64 GNU/Linux **Slim** inner ZIP
(SHA-256 `1d2bf89acb6ffe446cb6f71e195ba078694f5c940de0a7784690d162e34553d2`),
with a 128 MiB per-process address-space ceiling. This is not a whole-host
memory limit. The other platforms and variants were not exercised in
this local walkthrough.

See the [archive provenance](../research/managed-first-run/package-proof.json)
and the [independent walkthrough receipt](../research/managed-first-run/walkthrough-proof.json).
