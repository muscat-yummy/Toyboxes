# Static slim archive: independent checks

The verified native candidate is an x86-64 Linux static PIE built with
Rust 1.100.1, its `x86_64-unknown-linux-musl` target, `rust-lld`, and
`--no-default-features`. The recorded toolchain, dependency and
redistribution information is in [the toolchain record](static-toolchain.md).
The CLI binary is 2,042,240 bytes; its measured SHA-256 is:

```text
6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4
```

The [source-tree smoke checker](../scripts/smoke-package.py) inspects
program headers and dynamic tags separately from the packager. It checks
that the executable contains no `PT_INTERP`, `DT_NEEDED`, `DT_RPATH`,
or `DT_RUNPATH`. A static PIE can retain a dynamic relocation segment;
that segment does not imply a loader dependency. The ELF check establishes
linkage, not libc identity: the musl version and notice requirements come
from the pinned toolchain and link-map review. The checker verifies the
musl, compiler-rt, libunwind and Rust compiler-builtins notice bytes
separately from the Rust standard-library copyright inventory and
license texts.

Verify a trusted archive and its matching SHA-256 sidecar from a native
Linux x86-64 host. These commands are for test maintainers; running
the packaged CLI does not require Python, Rust or `setpriv`.

```sh
python3 scripts/test_package_smoke.py
setpriv --no-new-privs python3 scripts/smoke-package.py \
  dist/static/slim/*.zip --python-runtime none --linux-as-mib 128 --exercise-stop
```

The source tests cover archive hash/metadata, name and size constraints,
exact notice bytes, acceptance of a static relocation table and rejection
of loader, dynamic dependency and search-path tags. The executable test
extracts into a private temporary directory and launches the exact CLI
by absolute path with a clean, empty executable search path. It checks
the bundled Wasm sample, explicit Python-runtime absence, managed batch
completion and restart. It also observes two live counter guests, then
stops one while the other continues, then stops the second. The logical
reservations return from two to one to zero.

The observed Linux run used UID 1000, no effective capabilities, and
no-new-privileges. The checker applies the **128 MiB virtual address
space ceiling to each spawned CLI process**, not to the Python harness
or a whole machine. Inputs are local fixtures and no external service is
part of this test; the mechanism does not establish an OS egress limit.
The preceding smoke used Debian. The [separate Alpine 3.23.8
test](alpine-review.md) ran the same ZIP and checked abrupt owner
recovery. No real provider, older Linux kernel or noexec filesystem was
exercised. See the [host acceptance procedure](static-host-acceptance.md)
and [local measurements](static-measurements.md).
