# GNU/Linux Slim review build

Use this review package on x86-64 Linux with glibc. The Slim CLI runs the
included Wasm examples without bundled Python. This is not a release or a
static musl build. Windows and macOS are outside this integrated check.

## Verify and try

1. Obtain the review ZIP and its adjacent SHA-256 sidecar from the same
   trusted source. Use `sha256sum -c NAME.zip.sha256` from their directory,
   substituting the actual filename. Extract to a new directory.
2. Open `REVIEW.md` and `BUILD.json`. The latter identifies the exact source
   commit and tree, the inner archive and executable hashes, and which
   checks were actually completed for these bytes. The alpha version
   string alone does not identify the build. Checksums verify bytes,
   not the publisher's identity.
3. Verify the inner canonical ZIP with its own sidecar, then extract it
   into a fresh directory. See [Install from a ZIP](install.md).
4. From the folder containing the inner package's `PACKAGE.json`, try:

   ```sh
   ./bin/toyboxes doctor --json
   ./bin/toyboxes check-config examples/receipt.toybox --details --json
   ```

   These commands do not execute guests. Manifest details show settings
   and entry metadata, not pool admission or runtime eligibility.
5. To rehearse a managed batch, run the review's
   `managed-first-run.py` helper with host Python 3.11 or later:
   `python3 /path/to/managed-first-run.py --package /path/to/extracted/inner`.
   The helper uses an isolated temporary home and copies of two shipped
   examples. It checks the first successful batch, a named missing-input
   error with released reservations, and one explicit retry after
   restoring the original bytes. The CLI does not require host Python;
   only this optional helper does.

## Earlier checks are separate

The [first managed batch guide](managed-quickstart.md) pins the earlier
official build at `04c10110`. Its GNU Slim result does not verify a
different archive. The [plain-output comparison](plain-output-performance.md)
measured a 46,653-byte report sent through a pipe on local GNU/Linux:
median elapsed time went from 3.918 ms to 2.484 ms in that study. It
does not measure this review archive, guest-engine speed, or terminal
display performance. See `BUILD.json` for this package's own evidence.
