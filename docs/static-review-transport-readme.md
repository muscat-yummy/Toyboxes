# ToyBoxes static Slim, optional source review

This is a review-only transport for the x86-64 Linux musl Slim build from
[commit b9566787](https://github.com/muscat-yummy/Toyboxes/tree/b9566787e7917637cdf1dee2f3dd10147dcc1d87).
It is not a release, a change to the default distribution, or a replacement
for an earlier archive. The inner file retains its canonical version and
filename, so it may have the **same name** as an older archive. Keep the two
copies in different directories.

## Verify and try

1. In a new directory, verify the outer ZIP against the checksum supplied with
   the review. If you also downloaded the sidecar beside the ZIP, on Linux use
   `sha256sum -c ToyBoxes-static-slim-review-b9566787.zip.sha256`. A checksum
   checks bytes, not the identity of whoever provided it.
2. Extract the outer ZIP. In the extracted
   `ToyBoxes-static-slim-review-b9566787` directory, verify the inner ZIP:

   ```sh
   sha256sum -c ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-musl-slim.zip.sha256
   ```

3. Extract that inner ZIP into a fresh directory using a Linux extractor that
   preserves executable permissions. In its
   `ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-musl-slim` folder, try the
   included Wasm sample:

   ```sh
   TOYBOXES_HOME="$PWD/.toyboxes-review" ./bin/toyboxes run examples/hello.wasm
   ```

   Use a new, nonexistent `.toyboxes-review` path. The expected sample output
   is `Hello, ToyBoxes!`.

Slim does not embed Python. This archive is for matching x86-64 Linux hosts;
it does not grant network, host filesystem, or native guest access. It does
not include the Rust source workflow executor for the offline-report
example. No provider-specific memory or hosting compatibility is implied.

`BUILD.json` pins the source tree, Rust toolchain, executable and canonical
ZIP. The canonical ZIP contains ToyBoxes' license and component notices; keep
them with the executable. The outer ZIP has no second executable copy.
