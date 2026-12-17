# One scoped native comparison: bounded heating degree-days

Pre-data rule. Exact research parent bf889f9e52714dcf7df541a4123867bc8574a21e
tree c7549d1dcde90e6d5559fa394293daa44a9bbd58. Use existing immutable native
release examples and the exact ordinary 166 B Wasm
64972f4c8bc878a4bbc0943eab015f13fae49e11dfcb060e1ac4503f7ec545d9.
GNU Linux x86-64, official Rust 1.100.1, existing locked offline
no-default examples GNU release profile. MiniWasm 669,096 B
7479a29c853fda747429dace3d2417f7cc97e7a5e9489113606664b856680dea,
Wasmi reference 1,432,720 B
fc44334cf520543d48145c20f8b91f5954d1cad5ad1e0781ef79a8813784a57e.
Do not compare the original Mini executable that rejected this bytecode,
or rerun existing validation/discrepancy checks, change code, switch
features, use global profiles, rebuild unless an exact pin is unavailable
(in which case stop this frozen comparison), or extend capability,
resource, or fuel limits. No providers or security/exploit tests.

## Same practical work, separately bounded units

- Sustained primary: one process on each side, same argument tuple
  (-30,180,100,3660), fixed 64 calls. Synthetic 3,660-day heating
  degree-days (ten 365-day cycles plus ten days) yields 174,964 exactly
  every time. Mini 146,429 reached steps/call; Wasmi reference 153,745
  reached units/call. Independent periodic formula and sealed previous
  CLI witness; no extra iterations, data, inputs or padding.
- Short process/setup control: same bytes (-300,50,50,7), one call,
  result 2,447, Mini 309, reference 319.
- Independent ordinary per-call grants fixed Mini 200,000, reference
  250,000, both within their existing runner caps and 2B per-process
  requested budget when multiplied by 64. Those separate units are
  never converted, equated or used as elapsed/CPU proxies. Same typed
  output, args and invocation count are the equality contract.
- Before timing, independently verify each arm/case once with the
  new fixed cap and one call, ignoring all time fields. Check exact ELF,
  Wasm, known result and fuel, normal status and no state. If any
  mismatch, do not retune the grants, module or cases. No exploratory
  Wasmi resumption retest. The prior focused 30-pass/1-fail receipt,
  original stdout and unapplied optional test stay exactly as recorded.

## Timing boundary honesty and sole series

Both use the existing shared driver format. Fresh process per arm,
paired AB/BA adjacent, 31 rounds × two cases with mirrored case order
(124 launches), same quiet nonroot Linux machine, fresh private /tmp
tmpfs workspace and empty PATH, read-warm known immutable files,
external 128 MiB address space per child (not RSS limit or provider).
Exact wait4 helper SHA
68cc981969b6f733b52f22981d9227718f9ecfe1beea0f4aaa8dd33ca7d0e03e.
Bound stdout/stderr to 16 KiB each, timeout 30s. Before launch and
after any terminal/failure, persist and sync path-free bounded receipts,
including exact report semantic fingerprint and stage observations,
no ambient paths or unchecked raw child messages. No retries,
exclusions or substituted observations. Missing/zero wait4 CPU or RSS
is unknown, retained and conservative, not counted as a win.

Separate whole foreground wall, whole-child CPU and peak RSS from
reported local elapsed windows. Preparation is once after input read:
Mini decode+validate/lower plus signature versus Wasmi independent
shape check, Engine, eager Module compilation, export check and Linker.
This is each runner's route to ready state, not pure translation. Local
instantiate sums VM creation versus Store/limiter/instance/export/fuel
setup; local execute sums Mini advance versus Wasmi function call and
marshalling. Fresh state per invocation even in a warmed process with
one immutable preparation. The total includes the first execution:
this is amortized repeated execution, not an isolated steady-state
sample after a separately excluded warm-up or reused resident Store.
The enclosing iterations window also contains cleanup/checking/sampling;
do not add it to its child windows. Label all as example-runner
measurements, not pure dispatch, system resource limits, performance of
ToyBoxes, Python, mode/ABI outside this fixture, or cross-platform proof.

## Fixed interpretation, no code/adoption gate

The information decision is whether this particular bounded arithmetic
workload is close enough to the reference to merit further
specialization work despite known earlier rolling-loop evidence.
Primary only must have both runners' median aggregate
`execute_total` >=1 ms (minimum useful per-child signal), paired
median Mini/reference **whole-child CPU ratio <=2**, **>=24/31 known
CPU pairs <=2**, and upper Mini p95 child CPU <=2.5× lower reference
p95. Independently require analogous paired median and >=24/31 near
pairs for runner-reported execution (<=2), and reported execution p95
arm ratio <=2.5. Secondary footprint eligibility is at least 30% smaller
exact stripped runner ELF OR at least 1 MiB paired median peak RSS
saving. Exact raw semantics mandatory in both cases; unknown statistics
pessimistically bounded. Failure is no further optimization work from
this comparison, not inference of cause. The short case and preparation
are descriptive guardrails: no speed claim on small work from noise.
Meeting the screen only supports a later tightly scoped study, never
an executor switch or product flag. No fallback quantitative test on
another input, and no tuning count or thresholds once data start.
