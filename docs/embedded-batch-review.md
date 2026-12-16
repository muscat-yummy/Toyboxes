# Embedded Python preparation experiment

Goal: avoid compiling the same built-in interpreter separately for every
Python job in one foreground batch. This is not a new VM, runtime
package or security boundary. The Wasm engine, guest bytes, ABI,
scheduler and logical pool policy are unchanged.

## Boundary

- Both entry points (`Session::run` and managed CLI runs) reserve their
  entire batch before loading inputs. Only the loader's embedded selection
  takes the reuse path. A file-backed runtime override gets an
  independent preparation even if it contains the exact embedded bytes.
  Standalone Wasm and connected SDK jobs retain their independent paths.
- The preparation slot holds one eager module for the built-in runtime.
  Every job rechecks its spec, input sizes, module shape/imports and
  effective initial-memory limits before using that slot. Store-enforced
  limits continue to govern growth. There is no borrowing of another
  job's grant or discount to the nominal reservation.
- Each instance has its own store, linker, source, environment, virtual
  files, logs, fuel/continuation and host objects. No mutable guest state
  or cached execution stack is shared. The extra module handle is dropped
  before scheduling; engine lifetime follows its live Stores. A
  failure while preparing the batch discards that preparation before
  any guest runs and releases the admission.
- There is no global, cross-batch or disk cache. Eager preparation remains
  outside the guest lifetime fuel counter. An improvement in measured
  process RSS is not a new memory guarantee.

## Review and equivalence

Use trusted, feature-matched release builds and the shared fixture
corpus. The compared builds have the same embedded guest SHA-256:

```text
f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c
```

| Build | Executable bytes | SHA-256 |
| --- | ---: | --- |
| Portable alpha control | 2,317,576 | `bd9c8c881e0822aee04d3762c3a2dd65a15b0151f08d34af527af5ec7b06611f` |
| Batch-preparation candidate | 2,317,640 | `9c2ab30371a35d066c3d8f4791ff84e50df40ae8ceef1c1f1fb63f4ca9334b48` |

The independent comparator returned exact values in all 13 scenarios.
Checks include varying batch sizes; independent source, env and VFS;
memory/fuel limit ordering; failure to load a later script release and
retry; explicit override and missing override; and selective stop and
lease cleanup. Normalized behavior digest:

```text
6c9cc4b12499418323a5e8f9415b629c15e0db3ec733ad67926b93aa4aa4599e
```

```sh
cargo test --locked --all-features --lib engine::tests
cargo test --locked --lib language::tests
python3 scripts/check-python-batch-equivalence.py \
  --baseline /path/to/baseline/toyboxes --candidate /path/to/candidate/toyboxes
```

Engine tests verify one translation, private state, no override/shared
engine, and the final engine reference drop. A matching result
does not certify isolation for hostile tenants. Benchmark complete
caller paths separately using [paired CLI benchmarking](bench-compare.md).

## Adoption check

The [paired CLI results](bench-compare.md#local-observation-batch-local-pocketpy-preparation)
show a median peak process RSS reduction of 31.9% at four and 40.4% at
eight jobs. Direct single-job p95 increased 2.4%; managed single-job
p95 increased 3.9%. Both are within the local gate. The executable grew
64 bytes. The same fixture's reports retained their output and fuel
counts. This candidate is worth reviewing for adoption, not a new
physical memory guarantee or a provider result.

The original alpha with an older PocketPy build was checked using the
same sample as historical context. It consumes a different number of
fuel units despite matching output. It is not the control for this
code-only change. Native platform checks and release approval remain
separate.
