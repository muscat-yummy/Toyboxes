# No-JIT alternatives: evaluation gates

Do not substitute a new engine before it can satisfy the current stop,
resume, admission, metering and capability rules. Compare alternative
builds separately from the embedded module preparation change.

| Lane | What changes | Evidence and decision |
| --- | --- | --- |
| Wasmi 2.0.6 automatic dispatch | Current optimizing x86-64 build normally selects tail-call dispatch. Other targets may select a portable loop. Eager translation and the same interpreter ABI remain in force. | Retain as the control. Pin toolchain, build flags, package hash and target. |
| Wasmi 2.0.6 portable dispatch | `--features wasmi/portable-dispatch` selects the explicit loop even on the optimized x86-64 reference build. | A reversible comparison build, not a new VM or a changed default. No guest API, dependency version or grant change. Compare the same sources, workload and limits before any adoption. |
| Wasmi 2.0.6 indirect dispatch | The existing upstream optional encoding uses 16-bit operation indices rather than direct handler pointers. | Separate possible memory/CPU tradeoff. Do not combine two feature changes in a causal test. Not measured here. |
| Wasmtime with Pulley | Interprets its own bytecode without running generated native machine code. Compiling raw Wasm for Pulley still takes the optimizing compiler path; trusting precompiled artifacts is a different workload. | Async fuel yield/exhaustion is not a drop-in match for ToyBoxes' typed continuation and charged host dispatch. No size, RSS or performance claim for an unbuilt integration. |
| WAMR classic/fast interpreter | Optional instruction count metering, C implementation and separate build toolchain. | The documented limit terminates execution; no matching resumable continuation in the reviewed public hook. A new FFI, privilege, limit and conformance review would be required. Do not replace the current scheduler based on a small upstream binary. |

The exact Wasmi [build selector](https://github.com/wasmi-labs/wasmi/blob/73043945031ca07ab283bcad9d0d45c0c01cb4c7/crates/wasmi/build.rs)
and [dispatcher](https://github.com/wasmi-labs/wasmi/blob/73043945031ca07ab283bcad9d0d45c0c01cb4c7/crates/wasmi/src/engine/executor/handler/dispatch/mod.rs)
determine which backend actually runs. This Rust release's optimization
profile matters; a debug build may select portable dispatch already.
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
