# Preregistered MiniWasm warm study

This follows the exact [post-MSRV research source](https://github.com/muscat-yummy/ToyBoxes/commit/b3925634b3b700af198a22039d2617985736302a).
It does not remeasure a historical Wasmi comparison or change ToyBoxes.
The original three benign numeric fixtures and their byte identities
remain pinned in [the previous study](miniwasm.md).

## Phase 1: measure before implementing

1. Rebuild the stock stripped MiniWasm example with locked release
   dependencies on the same Rust 1.100.1 host. Check exact values and
   MiniWasm's own fuel. The primary run is the genuine 100,000-iteration
   rolling-checksum input (1,400,016 reached IR operations), not a change
   to the guest authority or default engine.
2. Test stock warm phase boundaries and run a separate native PC sampler
   with GNU gprof, if supported for our own process. Linking a profiler
   and retaining debug symbols makes a different observation binary.
   Use it only to identify broad execution hotspots; sampled function
   counts are not exact instruction costs. Keep prepare, instance
   initialization and warm execution distinctions. Do not alter host
   perf settings or try to bypass restrictions.
3. Separately count executed operation classes on the exact fixture.
   Counts are not timing. With the uninstrumented stock runner, pair
   the original workload with a reviewed control that changes only the
   loop XOR and multiply to drop. It preserves operand heights, branch
   trace and same MiniWasm fuel, but returns the independently known
   unchanged initial digest. It measures sensitivity to replacing those
   two operations, not the cost of stack checks alone or an achievable
   speedup.

Go to one Binary-handler experiment only if that family accounts for
at least 20% of the dynamic primary trace, execution rather than
prepare/initialization is demonstrably hot, and the control shows at
least 8% lower median **paired** warm execution and child CPU on 21
alternating fresh-process pairs. If profiling observations are too
coarse to rank inlined operations, state that. Do not “optimize” a
different path without a new hypothesis. The control is not the
candidate and never substitutes for running the same Wasm bytes.

## Phase 2: same input or no change

The only proposed change on success is the scalar binary operand
handling: one checked two-operand view above the active label floor;
existing integer functions and wrap/trap behavior; one replacement of
the left slot and one height update on success. Any uncommon invalid
internal state still fails closed. No instruction fusion, unchecked
access, feature/compiler override in the measured release, JIT, new
dependency, guest import, parser/cap change or backend promotion.

For the actual candidate, alternate at least 21 baseline/candidate
pairs. The same primary ELF compilation profile, rolling Wasm bytes,
argument vector, VM count and grant are required; collect aggregate
execute wall, whole-child CPU, RSS, file bytes and distribution. Keep
the result only if the median paired improvement reaches at least 15%
in rolling execute time and 10% in whole-child CPU. The normal i64
repeat and cold/remainder/trap controls must retain exact outcomes and
no sustained median time regression over 10% where timing is measurable.
For the warmed primary case tolerate at most 512 KiB median peak RSS
increase and at most 2% runner file growth. Cold launch times are noisy;
show their observations without claiming a hard bound.

Validation precedes candidate time interpretation. Use an independent
baseline/candidate trace comparison with the same typed arguments,
slice partitions and metering: equality of every returned/trapped/yield
observation and used count on finite fixtures, no partial reach across
a grant, zero-grant and sticky terminals, correct order above active
label floors, and the unchanged rejection/cap suite. The original Wasmi
comparison binds no relative adoption result here. This remains an
incompatible research executor for a deliberately small subset.
