# ToyBoxes GNU/Linux review package

This is a review snapshot, not a GitHub Release. Both original Linux
x86-64 GNU packages come from the exact
[manifest-details commit](https://github.com/muscat-yummy/ToyBoxes/commit/9ca14a3a087a03ce64ef77ef5684b0d210e29fc1)
and [GNU packaging job](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49784781653/job/153378520663).
`BUILD.json` separates the GitHub artifact, inner archive and executable
identities. The Default ZIP includes the limited embedded PocketPy
interpreter. The Slim ZIP omits it. Both include the built-in Wasm interpreter.

1. Verify the outer ZIP with its adjacent SHA-256 sidecar. Extract it in
   a new private directory. From the extracted review folder, verify the
   selected inner ZIP with its original sidecar using `sha256sum -c FILE`.
   A checksum confirms equality to an expected digest, not a signature.
2. Extract the selected inner ZIP in a new directory. Inside its single
   package folder, on compatible x86-64 GNU/Linux:

   ```sh
   ./bin/toyboxes --version
   ./bin/toyboxes doctor --json
   ./bin/toyboxes check-config examples/hello.toybox --details --json
   ```

   Use `chmod u+x ./bin/toyboxes` if your unzip tool discarded its
   executable permission. Read its included `LICENSE` and `THIRD_PARTY_NOTICES.txt`.

## What the checks do not show

- `doctor` reports runtime selection and local pool metadata. It does
  not check runtime binaries or open/recover the catalog. An absolute
  Python override is unverified, not known to work.
- Manifest details are parsed logical settings and entry metadata only.
  They neither read nor validate guest bytes, run the guest or admit it.
  Settings are not measured memory, CPU or host/provider limits.
- These are GNU/Linux binaries, not the static musl, Windows or macOS
  packages. They are not signed release substitutes. PocketPy is not
  CPython and does not imply pip, arbitrary imports or network support.
