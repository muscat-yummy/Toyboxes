# Install ToyBoxes from a ZIP

Use a ToyBoxes binary archive if one is available for your platform.
Running the CLI and its included guests does not require Cargo, Rust,
host Python, a service, an administrator account, or an internet
connection. A compatible OS is required. The dynamic archives depend on
system libraries; the static Slim archive does not need a shared C runtime. The optional
[detached PocketPy pack](python-pack.md) can be selected explicitly on
these Slim builds without changing the executable.
Use the [acceptance map](acceptance.md#verified-checkpoints) to find the
specific hosted workflow results. Workflow artifacts are time-limited and
are not signed releases.

## Choose an archive

| Target in archive name | Host |
| --- | --- |
| `x86_64-unknown-linux-gnu` | 64-bit Intel/AMD Linux with the required glibc system libraries. |
| `x86_64-unknown-linux-musl` (slim only) | Static 64-bit Intel/AMD Linux candidate for hosts missing glibc. No embedded Python. |
| `aarch64-apple-darwin` | Apple Silicon Mac. Intel Macs are not covered by this archive. |
| `x86_64-pc-windows-msvc` | 64-bit Intel/AMD Windows. A matching Windows system/CRT environment is required. |

The default archive includes the PocketPy interpreter in the CLI.
An archive with `-slim` runs WebAssembly without the embedded interpreter.
Both include common examples. Supported Default archives also ship the
[one-file freezer summary](python-file-input.md) and its two synthetic
inputs. The Slim archive omits these four files; its binary does not
execute Python without an explicitly configured compatible interpreter.
System requirements are those of the native binary that the release
workflow built and tested, not the minimum OS a Rust target might support.
The GNU Linux archive expects the standard glibc loader; an older glibc
can still fail with a missing symbol. The static musl archive does not
need an ELF interpreter or shared libraries. It still needs a compatible
x86-64 Linux kernel and permission to execute, and managed commands need
writable storage with working locks. The exact static ZIP ran in
[Alpine 3.23.8 userspace](alpine-review.md) on the test host's Linux kernel;
older kernels and hosting providers remain unverified.

macOS `PACKAGE.json` records the minimum deployment version encoded in
the binary, not evidence of a test on that version.

## Extract and run

Obtain the ZIP and its matching `.zip.sha256` sidecar from the same trusted
release or workflow. The checksum detects a changed or incomplete
download; it does not authenticate the publisher. Check the source
before running the binary. Do not override OS security controls to run
a file you cannot verify.

### Windows PowerShell

From the directory containing the downloaded files, substitute the
actual ZIP filename in the first line:

```powershell
$archive = Get-Item -LiteralPath '.\ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc.zip'
$expected = ((Get-Content -LiteralPath ($archive.FullName + '.sha256') -Raw).Trim() -split '\s+')[0]
if ((Get-FileHash -LiteralPath $archive.FullName -Algorithm SHA256).Hash -ne $expected) {
    throw 'ZIP checksum mismatch'
}
$destination = Join-Path $HOME 'ToyBoxes'
$packageDir = Join-Path $destination $archive.BaseName
if (Test-Path -LiteralPath $packageDir) { throw 'Choose a fresh destination' }
Expand-Archive -LiteralPath $archive.FullName -DestinationPath $destination -ErrorAction Stop
Set-Location -LiteralPath $packageDir -ErrorAction Stop
.\bin\toyboxes.exe --version
.\bin\toyboxes.exe run examples/hello.wasm
```

Extract to a new user-owned directory, or choose a different destination
if that version is already installed. Explorer can also extract the ZIP;
open PowerShell in the extracted folder that contains `bin` and `examples`.

### Linux or macOS

Substitute the actual ZIP filename, including the platform and optional
`-slim` suffix. The command stops if verification fails or the package
directory already exists.

```sh
archive='ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-gnu.zip'
destination="$HOME/ToyBoxes"
package_dir="$destination/${archive%.zip}"
if [ "$(uname -s)" = Darwin ]; then
    shasum -a 256 -c "$archive.sha256"
else
    sha256sum -c "$archive.sha256"
fi &&
test ! -e "$package_dir" &&
mkdir -p "$destination" &&
unzip -n "$archive" -d "$destination" &&
cd "$package_dir" &&
./bin/toyboxes --version &&
./bin/toyboxes run examples/hello.wasm
```

Info-ZIP `unzip` keeps the executable bit. A graphical extractor or a
file transfer that drops it may require `chmod u+x ./bin/toyboxes`.
If the host has no archive extractor, unpack on another machine and
copy the extracted directory to the host. On a filesystem mounted
`noexec`, changing the file mode is insufficient; use an operator-owned
location where execution is permitted. A macOS download may be subject
to signing or notarization policy; use an artifact accepted by your host.

The sample prints `Hello, ToyBoxes!`. Add the installed `bin` directory
to your own PATH if you prefer `toyboxes` without a path.

## Manage the install

Keep the entire extracted package, including `LICENSE`,
`THIRD_PARTY_NOTICES.txt`, `THIRD_PARTY/`, `runtimes/python/licenses/`
and `toolchain/`, when redistributing it. The notices list source
components and licenses; they do not imply every component is linked. No extra download is necessary for the embedded
runtime. `PACKAGE.json` records the target, version, variant and hash of
the native executable. Documentation and runnable sample files are separate from the executable.
Links to source or developer tooling refer to the source checkout, not
to copies bundled in the binary archive.

Install another version into a new directory before removing an older
one. State under `TOYBOXES_HOME` or `.toyboxes` is separate from
the executable. Use a private working directory or set
`TOYBOXES_HOME` to an explicit private local path. Managed registrations
remember absolute guest file paths, so moving the original guest files
can require re-registering them. See [the CLI guide](cli.md) for commands.

## Create a package from source

Python 3.11+ is used **only** by the packaging tool. Build the binary on a
matching native host with Rust and the target's usual toolchain. Example
for GNU Linux x86-64:

```sh
cargo +stable build --locked --release --target x86_64-unknown-linux-gnu
rust_notices="$(rustc +stable --print sysroot)/share/doc/rust/COPYRIGHT-library.html"
python3 scripts/package.py \
  --binary target/x86_64-unknown-linux-gnu/release/toyboxes \
  --target x86_64-unknown-linux-gnu --variant default \
  --rust-notices "$rust_notices" --output-dir dist
```

Pass the standard-library notices from the same Rust toolchain that
built the binary. If you select another toolchain, change both the
build and the sysroot command. Both variants carry these notices, plus
the matching MIT, Apache-2.0 and LLVM exception texts. The packager
refuses to produce an archive if they are missing. Unpacking the ZIP
does not require a Rust toolchain.

For the slim archive build with `--no-default-features` and package the
result with `--variant slim`. Use a distinct build output or save the
default binary before overwriting it. CLI distributions do not enable
the experimental connected I/O SDK.

### Build the static Linux slim archive

Run this only on the build host. On x86-64 Linux, use the official Rust
1.100.1 toolchain and its bundled linker and musl target. No separate
system musl toolchain is needed for ToyBoxes.

```sh
rustup toolchain install 1.100.1 --profile minimal --target x86_64-unknown-linux-musl
CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld \
  cargo +1.100.1 build --release --locked --target x86_64-unknown-linux-musl --no-default-features
rust_notices="$(rustc +1.100.1 --print sysroot)/share/doc/rust/COPYRIGHT-library.html"
python3 scripts/package.py \
  --binary target/x86_64-unknown-linux-musl/release/toyboxes \
  --target x86_64-unknown-linux-musl --variant slim \
  --rust-notices "$rust_notices" --output-dir dist/musl
```

The resulting archive name ends in `-x86_64-unknown-linux-musl-slim.zip`.
The packager rejects an interpreter, needed shared libraries, library
search paths, or mismatched notices. It includes the pinned Rust 1.100.1
standard-library, musl, LLVM compiler-rt, LLVM libunwind and Rust
compiler-builtins notices.
Extract it and run it using the same Linux commands above. This archive is not a default build and cannot use the
Python examples without a separately configured compatible interpreter.

### Packaging verification

The tool checks native executable headers, architecture and the expected
linkage profile. It does not establish the binary's compiler provenance,
Rust features, or minimum supported system. Run the [archive smoke
checks](distribution-review.md) against each target's extracted artifact
before release.

The tool writes an archive and its SHA-256 sidecar without replacing
existing output files. File ordering, modes and timestamps are fixed, and
entries are uncompressed. Byte-identical inputs produce byte-identical
ZIPs; this does not imply reproducible native compilation. The packager
does not download tools or dependencies, run the supplied binary, publish
archives, or install anything for the user.
