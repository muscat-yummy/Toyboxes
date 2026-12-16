# Alpine userspace verification

The frozen x86-64 Linux static Slim ZIP ran in the official **Alpine 3.23.8**
[mini root filesystem](https://dl-cdn.alpinelinux.org/alpine/v3.23/releases/x86_64/)
using the test host's Linux kernel. This is execution with Alpine's actual
userspace, not just static ELF inspection on a glibc host. It is not a
separate booted kernel, an Alpine installation on another machine, or an
Altare acceptance test.

| Input | SHA-256 |
| --- | --- |
| Alpine x86-64 minirootfs | `56e2810205c17a5dff78cdd7b2c2af4ccdef16f18d765d5bb0f527438b136676` |
| Frozen ToyBoxes static Slim ZIP | `4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43` |
| ToyBoxes executable inside ZIP | `6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4` |

The official image digest and release ZIP sidecar were checked before
extraction. An explicitly different expected ZIP digest was rejected
before the launcher ran. A separate rerun reproduced these results:

- The archive's executable ran with UID/GID 1000, no effective
  capabilities, no-new-privileges, and a **128 MiB virtual address-space
  limit per process**. No glibc loader was present at the expected system
  paths, and no C compiler, Rust, Cargo or Python was found on the Alpine
  system PATH. ToyBoxes itself ran on a fresh empty PATH.
- The Wasm greeting succeeded; Python without a configured guest returned
  `E_PYTHON_RUNTIME`. Neither standalone invocation created a pool.
- Two finite managed jobs held distinct allocations. A duplicate start
  was refused. Stopping west kept east running and reduced reservations
  from two to one. Stopping east left no reservation.
- Abruptly terminating the test's own foreground process marked both
  registrations interrupted and reclaimed their leases. Restarting east
  ran it afresh. After stopping it and removing both registrations, the
  list and used pool counters were empty.

The maintainer [outer launcher](../scripts/test-alpine-static.py) stages
the official Alpine userspace and mounts the package read-only with a
disposable writable working directory. It converts guest-root symlinks
such as `/bin/busybox` into equivalent relative links inside the staged
image; the executables are unchanged. Alpine's BusyBox
[inner check](../scripts/smoke-alpine.sh) calls the extracted executable
directly and compares its version with the validated package metadata.
Run the host harness as an ordinary Linux x86-64 user with Python 3.12+,
Bubblewrap, `setpriv`, `prlimit`, and support for unprivileged namespaces.
Those tools are for this test only.

```sh
setpriv --no-new-privs python3 scripts/test-alpine-static.py \
  --rootfs /path/to/alpine-minirootfs-3.23.8-x86_64.tar.gz \
  --archive /path/to/ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-musl-slim.zip \
  --zip-sha256 4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43
```

The `setpriv` prefix makes no-new-privileges explicit on hosts where
it is not already inherited. These checks do not establish compatibility
with other kernels, writable paths on a hosting service, or an aggregate
128 MiB memory budget. The workloads use no external services, but this
harness does not impose or test an OS egress policy. No host privileges
or configuration changes are required by the ToyBoxes CLI itself.
