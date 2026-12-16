# Current static Slim review plan

This checkpoint tests a new artifact built from
[the offline-report source checkpoint](https://github.com/muscat-yummy/ToyBoxes/commit/b9566787e7917637cdf1dee2f3dd10147dcc1d87),
tree `7003646dad1dcc54e1bdcfb93568ec6659b7c129`. It does not change that
source, the older static artifact, the current Cargo version, the
production runtime defaults or GitHub Releases.

The previous verified static Slim archive is
`4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43`
with executable SHA-256
`6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4`.
It remains separately available. Filename and Cargo version alone do not
distinguish builds. The new transport is therefore named for the reviewed
source commit and contains an unchanged canonical inner package name and
its own checksum. Verify the intended artifact, not merely a filename.

## Review gate

1. Use the existing musl build lane: x86_64-unknown-linux-musl, pinned
   Rust 1.100.1 and its self-contained toolchain, `--release --locked
   --no-default-features`. Verify the standard/CRT and LLVM notices
   before packaging, plus a static ELF with no declared ELF interpreter,
   shared library dependency or loader search path. Slim omits the
   embedded guest; this is not a claim every form of Python override
   is impossible.
2. Verify both the canonical inner archive and the separately named
   review transport by exact checksum, then extract the **inner** archive
   to new private directories. Run from that exact executable, not a
   Cargo target picked by name. Existing packaging checks validate the
   inner package name and contents. No loader or format bypass.
3. In the pinned official Alpine 3.23.8 x86-64 userspace fixture, verify
   that the host compiler, Rust and Python are not needed and there is
   no glibc loader. Inherited no-new-privileges, no effective
   capabilities, UID/GID 1000, empty runtime PATH and 128 MiB address space
   per process. Check normal finite runs, stopped-peers lease reclamation,
   owned abrupt exit recovery and diagnostic limits. Use the authorized
   local test sandbox; do not work around namespace restrictions.
4. Compare exact old and new executables on the same finite tests and
   Linux filesystem with matched controls. Report whole-child CPU,
   elapsed wall, peak per-process RSS and exact output/fuel. The source
   revisions contain multiple changes, so this is a distribution-level
   comparison, not a causal estimate of one optimization.

Alpine userspace shares the current Linux kernel. The run is not a booted
Alpine system or Altare test, cannot verify provider limits or egress
policy, and does not validate CPython or a long-running Discord bot.

## Build identity

The clean source tree above was built offline with Rust 1.100.1
(`20ddd01716a87c0fcf06ae4752d85a4abc15bcdf`) for
`x86_64-unknown-linux-musl` using `rust-lld` and a fresh target
directory. A Linux ELF inspection found a stripped x86-64 static PIE,
no PT_INTERP, DT_NEEDED, RPATH/RUNPATH or GLIBC version requirement.
The new candidate executable is 2,044,768 bytes, SHA-256
`308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405`,
2,528 bytes larger than the exact previous executable. This is not a
universal Linux support claim.

The test userspace is the pinned [official Alpine minirootfs 3.23.8 x86-64](https://dl-cdn.alpinelinux.org/alpine/v3.23/releases/x86_64/alpine-minirootfs-3.23.8-x86_64.tar.gz)
SHA-256 `56e2810205c17a5dff78cdd7b2c2af4ccdef16f18d765d5bb0f527438b136676`.
The build procedure keeps both old and new executable identities intact.

## Reproduce the host/Alpine check

This source-only test uses Python 3.12+, bubblewrap, prlimit and setpriv on
a Linux host already authorized to use the disposable namespaces. Those
are maintainer test tools, not requirements of the reviewed executable.
Use the exact canonical inner archive and checksum extracted from the
review transport, without renaming it, plus the pinned minirootfs.

```sh
setpriv --no-new-privs python3 scripts/test-alpine-static.py \
  --rootfs /path/to/alpine-minirootfs-3.23.8-x86_64.tar.gz \
  --archive /new/private/folder/ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-musl-slim.zip \
  --zip-sha256 2c521a0b440c5f66c1944d6a895b8e9d7c994fac8a09bf6fe8b2864e05b71813 \
  --check-pool-batches diagnostics
```

For comparison, feed the exact previous canonical archive from its own
directory with SHA `4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43`
and `--check-pool-batches legacy`. The optional module retains the stock
lifecycle smoke and adds known Wasm completion and overcommit checks.
Neither command accesses a running provider app.

## Independent archived runs

Both exact static Slim archives ran inside the same pinned Alpine userspace
with the host Linux kernel. The inner shell verified its Alpine release and
musl loader, absence of glibc/compiler/Rust/Python, UID/GID 1000, zero
effective capabilities, no-new-privileges, and a 128 MiB inherited
address-space limit. The trusted CLI children ran with empty PATH.

- The greeting and Slim no-runtime refusal passed. Selective stop left the
  untargeted peer running and charged. Killing only the local test-owned
  foreground process left both rows interrupted with zero used
  reservations. Explicit restart and cleanup passed. Nothing restarted
  itself.
- In two fresh pools per artifact, 4 and 8 finite Wasm jobs produced exact
  named successful reports and durable logs, 70 fuel each, with no
  resources held. These were actual batch runs, not inferred from ELF
  metadata.
- For each of memory, storage and CPU, two individually valid
  registrations were over the aggregate pool ceiling. Both artifacts
  refused the whole batch with one structured `E_POOL`, keeping rows
  created, fuel zero, logs empty and counters zero. The older archive
  returned its generic capacity message. The current one identified
  respectively 8,388,608 bytes of configured memory, 1,024 bytes of
  configured storage and 1 millicore of CPU. This is not OS OOM telemetry.
- The first draft of the extra test used an absolute manifest entry and
  was refused by the existing relative-path policy. The final harness
  copies the pinned fixture into the private manifest directory and uses
  a relative entry. Neither executable changed for the successful reruns.

The old and new final observations correspond to these raw log SHA-256
values, without claiming independent kernels or machines:
`c5325f44b9a686594da4769938ff0456fd6f152af31794f0a6e77fe64289cc62`
and
`d2677a524ff63bdcfc5653f18e422e883f8284245bc2e58e14e3c975d7b7f0b3`
respectively.

## Transport identity and disposition

| Review artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| Outer `ToyBoxes-static-slim-review-b9566787.zip` | 3,960,118 | `5b2584d2e8e97233116fc3a84bb720d5c058b9ddee7ecaa774e0c3459656e0e0` |
| Canonical inner musl Slim ZIP | 3,955,475 | `2c521a0b440c5f66c1944d6a895b8e9d7c994fac8a09bf6fe8b2864e05b71813` |
| Candidate `bin/toyboxes` | 2,044,768 | `308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405` |

The canonical inner ZIP and the outer transport each reproduced byte-for-byte
in two packaging runs. These were two packaging runs of the same linked
build, not two independent compiler builds. The inner was produced from the
unmodified source checkpoint with its standard and CRT/LLVM notices; the
outer adds only `BUILD.json`, `REVIEW.md` and the canonical ZIP's
sidecar alongside the unchanged inner bytes. Preserve both sidecars. The
original static ZIP and original runtime defaults are unchanged.

Keep for optional source review only. Paired native performance is in
[current static measurements](current-static-measurements.md). The
evidence supports an x86-64 Linux Slim candidate, not a default promotion,
provider deployment, CPython or a claim that one patch caused every
measured difference.

To recreate the outer transport after producing the canonical inner ZIP
twice from the frozen source, pass the two different package directories
(with their original sidecars) to the review-only wrapper:

```sh
python3 scripts/package-static-review.py \
  --inner-dir "$first_inner_dir" --repeat-inner-dir "$second_inner_dir" \
  --output-dir "$new_review_dir"
```

This wrapper checks the exact current inner bytes and manifest before
creating a separate output. It will not substitute the previous archive
or overwrite an existing output.
