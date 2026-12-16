# No-JIT alternatives: evaluation gates

Do not substitute a new engine before it can satisfy the current stop,
resume, admission, metering and capability rules. Compare alternative
builds separately from the embedded module preparation change.

| Lane | What changes | Evidence and decision |
| --- | --- | --- |
| Wasmi 2.0.6 automatic dispatch | Current optimizing x86-64 build normally selects tail-call dispatch. Other targets may select a portable loop. Eager translation and the same interpreter ABI remain in force. | Retain as the control. Pin toolchain, build flags, package hash and target. |
| Wasmi 2.0.6 portable dispatch | `--features wasmi/portable-dispatch` selects the explicit loop even on the optimized x86-64 reference build. | A reversible comparison build, not a new VM or a changed default. No guest API, dependency version or grant change. Compare the same sources, workload and limits before any adoption. |
| Wasmi 2.0.6 indirect dispatch | The existing upstream optional encoding uses 16-bit operation indices rather than direct handler pointers. | Measured separately below. Useful local memory signal with independently prepared override guests, not a default change. |
| [MiniWasm research executor](miniwasm.md) | Independent safe Rust engine for one integer function, validated with the existing wasmparser, with finite slices and no imports or linear memory. | Compare with Wasmi on a bounded integer-only corpus. Not a replacement runtime or a fallback. |
| Wasmtime with Pulley | Interprets its own bytecode without running generated native machine code. Compiling raw Wasm for Pulley still takes the optimizing compiler path; trusting precompiled artifacts is a different workload. | Async fuel yield/exhaustion is not a drop-in match for ToyBoxes' typed continuation and charged host dispatch. No size, RSS or performance claim for an unbuilt integration. |
| WAMR classic/fast interpreter | Optional instruction count metering, C implementation and separate build toolchain. | The documented limit terminates execution; no matching resumable continuation in the reviewed public hook. A new FFI, privilege, limit and conformance review would be required. Do not replace the current scheduler based on a small upstream binary. |

The exact Wasmi [build selector](https://github.com/wasmi-labs/wasmi/blob/73043945031ca07ab283bcad9d0d45c0c01cb4c7/crates/wasmi/build.rs)
and [dispatcher](https://github.com/wasmi-labs/wasmi/blob/73043945031ca07ab283bcad9d0d45c0c01cb4c7/crates/wasmi/src/engine/executor/handler/dispatch/mod.rs)
determine which backend actually runs. This Rust release's optimization
profile matters; a debug build may select portable dispatch already.
The guest's Wasm tail-call proposal is still disabled in both builds.
The host interpreter's dispatch implementation is a separate choice and
does not let the guest execute native code.
[Pulley configuration](https://docs.wasmtime.dev/examples-pulley.html),
[Wasmtime fuel](https://docs.wasmtime.dev/api/wasmtime/struct.Store.html#method.fuel_async_yield_interval)
and the [WAMR C API](https://github.com/bytecodealliance/wasm-micro-runtime/blob/main/core/iwasm/include/wasm_export.h)
show the contract differences. Upstream Apache-2.0/LLVM terms are not
permission to skip transitive or linked component review.

Compare normal and alternate release executables with
[paired CLI tests](bench-compare.md). The same output, fuel, error and
cancellation behavior are mandatory before interpreting speed. Use
the [week gates](engine-week.md) for RSS, singleton latency and evidence.
A build feature experiment does not grant more host authority.

## Reproduce the portable-loop comparison

Use the same source, official Rust 1.100.1 and unchanged locked Cargo
dependencies. Save the two executables separately because each release
build writes the same target path.

```sh
cargo +1.100.1 build --release --locked
cp target/release/toyboxes /your/test/dir/toyboxes-auto
cargo +1.100.1 build --release --locked --features wasmi/portable-dispatch
cp target/release/toyboxes /your/test/dir/toyboxes-portable

python3 scripts/check-python-batch-equivalence.py \
  --baseline /your/test/dir/toyboxes-auto --candidate /your/test/dir/toyboxes-portable

python3 scripts/bench-compare.py \
  --baseline /your/test/dir/toyboxes-auto --candidate /your/test/dir/toyboxes-portable \
  --guest examples/hosting/counter.wasm --rounds 11 --cpu-millicores 1000 \
  --memory-mib 8 --storage-kib 0 --output counter-parity.json

python3 scripts/bench-compare.py \
  --baseline /your/test/dir/toyboxes-auto --candidate /your/test/dir/toyboxes-portable \
  --guest examples/python/main.py --rounds 9 --output python-parity.json
```

This selection is a build-only option for maintainers. It changes no
manifest, CLI or SDK permissions. Do not compare results from a debug
baseline, a different Python artifact, or a separate source revision.

## Result: retain automatic dispatch on the tested x86-64 host

Exact GNU Linux x86-64 release builds from identical runtime source and
the same embedded PocketPy bytes:

| Build | Executable bytes | SHA-256 |
| --- | ---: | --- |
| Automatic host dispatch | 2,317,640 | `9c2ab30371a35d066c3d8f4791ff84e50df40ae8ceef1c1f1fb63f4ca9334b48` |
| Explicit portable loop | 2,321,568 | `be9bcd211ae5f74d2ec94b0c6b2ed3b416771f90d98c614ded52830d4de7a95e` |

The same local 13-case equivalence corpus passed. Both timed workloads
used the 128 MiB per-process virtual address-space ceiling, and all
200 timed runs matched output and fuel while the lifecycle checks passed.
The counter uses 8 MiB logical memory and 1,000 millicores per guest;
the Python sample uses 10 MiB and 250 millicores. A millicore setting is
a scheduling weight, not a count of native cores or CPU pinning.

Arrows below go from automatic dispatch to the explicit loop. These
are medians of alternating pairs, not universal runtime ratios.

| Workload | Wall median ms | Child CPU median ms | Median process peak RSS KiB |
| --- | ---: | ---: | ---: |
| counter-11, run 1 | 303.666 → 302.747 | 41.520 → 82.923 | 2,420 → 2,460 |
| counter-11, start 4 | 306.157 → 324.224 | 157.802 → 316.546 | 2,696 → 2,720 |
| counter-11, start 8 | 312.564 → 620.505 | 291.521 → 616.890 | 2,996 → 3,040 |
| python-9, run 1 | 276.118 → 276.088 | 27.121 → 32.943 | 5,312 → 5,340 |
| python-9, start 4 | 279.907 → 280.933 | 51.439 → 80.001 | 9,360 → 9,312 |
| python-9, start 8 | 281.473 → 296.497 | 83.002 → 141.098 | 14,492 → 14,624 |

- `counter-11`: 110 commands; guest SHA-256 `647e9a5a647a5d4a3fd39a09eeeea06f210012780819f58f881f2af3d8ce1730`, 72,000,072 fuel per guest.
- `python-9`: 90 commands; guest SHA-256 `177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5`, 15,615,749 fuel per guest.

At eight counter jobs, median child CPU more than doubled and observed
RSS did not improve. The Python sample also used more CPU at eight jobs
without a useful RSS reduction. The alternate is 3,928 bytes larger.
This is a **no-go for replacing the optimized automatic choice** on this
tested host, not a reason to remove the portable path on platforms where
it is needed. These data do not compare separate engines or measure
every supported platform. The orthogonal compact/indirect encoding was measured separately below.

## Result: compact indirect encoding is workload-dependent

This is a separate comparison from the portable loop. With the same
Wasmi 2.0.6 and optimized host dispatcher, the feature
`wasmi/indirect-dispatch` makes the encoder write 16-bit handler indices
instead of directly embedded handler pointers. It also selects the
upstream `wasmi_ir/slot16` feature. This changes the bytecode format
and per-instruction lookup inside this interpreter, not the guest ABI.
See [the pinned encoder](https://github.com/wasmi-labs/wasmi/blob/73043945031ca07ab283bcad9d0d45c0c01cb4c7/crates/wasmi/src/engine/translator/func/encoder.rs#L686-L703).

The direct-encoding release above is the control. The matching
`cargo +1.100.1 build --release --locked --features wasmi/indirect-dispatch`
executable is **2,381,952 bytes** (+64,312), SHA-256
`d1c660054a4fbdfa6a50a168b5904709474b4049f8b040fa2392e6972888cc9e`.
Build neither variant with `wasmi/portable-dispatch` for this comparison.
There was no source, Cargo manifest, dependency version or embedded
guest change.

All eight focused engine tests and the 13-scenario release comparator
passed. Alternating paired measurements used a 128 MiB address-space
ceiling per child. Eleven rounds each for the counter and embedded
Python workloads and nine for explicit-override Python produced **310
successful timed commands**, with the same output and fuel and passing
lifecycle checks. Explicit override used the same 370,569-byte file
copied from the reviewed embedded guest
(`f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c`).
That origin does not participate in batch preparation reuse.

| Workload | Wall median ms, direct → compact | Child CPU median ms, direct → compact | Median process peak RSS KiB, direct → compact |
| --- | ---: | ---: | ---: |
| Counter, 4 jobs | 314.707 → 312.253 | 162.404 → 169.619 | 2,704 → 2,800 |
| Counter, 8 jobs | 338.898 → 326.764 | 318.354 → 320.034 | 2,996 → 3,056 |
| Embedded Python, 4 jobs | 285.657 → 280.873 | 51.663 → 52.844 | 9,332 → 8,688 |
| Embedded Python, 8 jobs | 284.339 → 286.145 | 88.263 → 82.934 | 14,576 → 13,936 |
| Explicit Python override, 4 jobs | 324.283 → 321.729 | 97.401 → 94.988 | 13,400 → 11,072 |
| Explicit Python override, 8 jobs | 390.958 → 377.446 | 202.728 → 190.888 | 24,156 → 19,264 |

```sh
python3 scripts/bench-compare.py \
  --baseline /path/to/toyboxes-direct --candidate /path/to/toyboxes-compact \
  --guest examples/python/main.py --python-pack runtimes/python/pocketpy.wasm \
  --rounds 9 --require-parity --output compact-override.json
```

**Decision: keep the default direct encoding.** Embedded batches saved
about 640 KiB at four and eight jobs, below the agreed default-change
threshold. The counter had no peak RSS win. For explicitly supplied
interpreters compiled independently, measured peak RSS fell about 17%
at four jobs and 20% at eight jobs. That warrants an optional
maintainer build experiment for this workload, not an automatic
setting or universal improvement claim. Repeat with distinct, reviewed
guest modules and native target measurements before recommending it
for deployment. No provider, real bot, or guest network grant was used.
