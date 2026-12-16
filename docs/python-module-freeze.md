# Two first-party Python modules, offline

This is a compatibility proof for build-time vendoring, not a new
ToyBoxes module loader. The shipped PocketPy guest, Pack 1, CLI, SDK,
guest ABI and default capabilities stay unchanged. The example uses two
short, reviewed modules to convert integer Celsius readings into tenths
of a degree Fahrenheit and summarize them. The sample runs as one
finite script with a 9 MiB logical guest envelope, guest files denied and
the normal lifetime fuel budget.

## What the stock guest can do

The stock interpreter receives exactly one bounded UTF-8 entry. The
entry's host directory and `PYTHONPATH` are not import roots. PocketPy's
default [file import callback](https://github.com/pocketpy/pocketpy/blob/1f8d1cc1e31dd06d77884bfe4dba29e183a8fdf9/src/interpreter/vm.c#L15-L30)
returns no source in the shipped OS-disabled build. Normal
[import resolution](https://github.com/pocketpy/pocketpy/blob/1f8d1cc1e31dd06d77884bfe4dba29e183a8fdf9/src/public/ModuleSystem.c#L150-L231)
can still find already registered and built-in source modules. Python's
`toyboxes.read` is a separate explicit private-data operation, not a
hook in import resolution.

On the exact stock guest, `exec(source, globals)` populated an explicitly
supplied dictionary, whose selected function could be passed to a second
dictionary. This is a useful *zero-Wasm-rebuild* alternative for owned code.
The generator checks three exact reviewed sources, emits a single entry,
and connects their named functions explicitly. It does not register a
module or execute a source string supplied through data, the environment
or a private file at runtime. Namespace dictionaries are not an isolation
boundary between modules. Use a single entry when preserving ordinary
`import` statements is not required.

The same stock probe observed no `sys.modules`, `sys.path`,
`sys.meta_path`, or standalone `types` module. The presence of a small
`importlib` module is not evidence of a supported installer or import hook.

## Actual imports in the isolated proof guest

[The entry](../research/python-module-freeze/report.py) uses an ordinary
`from toy_station_summary import summarize`. That module in turn uses
`from toy_station_scale import fahrenheit_tenths`. The two distinct module
sources are frozen into PocketPy's existing lazy, in-memory source
registry during a separate guest build, just as the original guest
already freezes the first-party CSV subset. Module resolution,
compilation and execution occur inside Wasm under the same budget. No
runtime file callback, directory traversal, `sys.path` edit, package
registration API or new host import is added. “Two names” applies to the
modules added by this proof; the ordinary built-in library is not replaced.

The sample returns one line:

```json
{"count":3,"peak_f10":878,"total_f10":1932}
```

Each reading must be an integer in −100 through 100. The list must
contain 1 through 16 readings. These caps belong to the sample, not to
all Python scripts. The build proof pins two module files and limits each
to 2,048 UTF-8 bytes without NUL (4,096 combined); it does not discover
or accept a module directory. The entry remains a separate ordinary
operator-selected `.py` file and is not a third frozen module.

Use only known artifacts from reviewed source. `TOYBOXES_PYTHON` chooses
the **whole** guest at an absolute operator-owned path; it does not choose
individual modules and does not read a package checksum. An unavailable
or invalid override still fails rather than silently trying another
interpreter. Do not use an unknown binary simply because its imports fit
the interface.

## Reproduce from this checkout

The generator uses Python only as a maintainer/build-time tool. Execution
uses ToyBoxes and its selected Wasm guest, not host Python. Both runs
below use a new local scratch directory and no initialized pool.

```sh
work="$(mktemp -d)"
root="$(pwd)"
python3 scripts/link-python-module-example.py --output "$work/linked-report.py"
sed 's/^entry = "report.py"$/entry = "linked-report.py"/' \
  research/python-module-freeze/report.toybox > "$work/linked-report.toybox"

TOYBOXES_HOME="$work/unused-pool" \
TOYBOXES_PYTHON="$root/runtimes/python/pocketpy.wasm" \
  toyboxes run "$work/linked-report.toybox" --json
```

For real imports, first obtain the exact pinned local archives described
in [the guest build instructions](../runtimes/python/README.md). This
separate builder needs x86-64 Linux and Python 3.12 or later. It reads no
network, rechecks the PocketPy 2.2.1 and WASI SDK 35 checksums, and outputs
only after reproducing the original guest and two byte-identical
candidate builds. It uses the existing stock tools and flags.

```sh
python3 scripts/rebuild-pocketpy-module-proof.py \
  /path/to/pocketpy-2.2.1.tar.gz /path/to/wasi-sdk-35.0-x86_64-linux.tar.gz \
  --out "$work/module-proof.wasm" > "$work/build.json"

TOYBOXES_HOME="$work/unused-pool" TOYBOXES_PYTHON="$work/module-proof.wasm" \
  toyboxes run research/python-module-freeze/report.toybox --json
```

Use the exact checked-in sample files. Neither script is an installer or
accepts arbitrary replacement source. No binary is committed by this
study. Any future redistribution of a derived guest must carry the
project MIT and the [existing linked guest notices](../runtimes/python/licenses/).

## Exact local build and shape evidence

The [build receipt](../research/python-module-freeze/build-proof.json)
records PocketPy 2.2.1, the pinned WASI SDK 35 archive, the original 15
runtime/source/notice entries, and the two source digests. The stock guest
reproduced the frozen 370,569-byte **f2035cbd…** payload. The two builds
of the alternate runtime matched each other locally:

| Guest | Bytes | SHA-256 |
| --- | ---: | --- |
| Stock | 370,569 | `f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c` |
| Frozen proof | 371,501 | `c8caf3214bfaf924d8f7c8144e304cb98a8bae6f2156ed8de87a7fd1dedaffbb` |

The [independent structural receipt](../research/python-module-freeze/abi-proof.json)
identifies only code (+52 bytes) and initialized data (+880 bytes)
changes. The five typed `toyboxes` imports, two exports, 18 initial
non-shared wasm32 pages, fixed 420-slot table, and code/body limits stayed
within the unchanged profile. The stock CSV and both new source strings
were checked; the separate entry script is absent from the Wasm data.
This is shape evidence, not a whole-process memory measurement,
runtime validation or a proof that every override is safe.

## Local execution and refusal evidence

All 18 cases in the [independent execution receipt](../research/python-module-freeze/functional-proof.json)
passed on the exact [previously reviewed static Slim](https://github.com/muscat-yummy/ToyBoxes/blob/33428c7992f6c338c725039066ea40ea2dd43729/docs/current-static-review.md)
host (ELF SHA-256
`308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405`).
The host was separate from both guests; the observed execution used
fresh unprivileged Linux processes, empty PATH, and a 128 MiB
address-space limit per process. No host report files or pool were
created.

| Exact workload | Interpreter and route | Result |
| --- | --- | --- |
| Ordinary `report.py`, both adjacent source files actually present | Stock, explicitly selected | `E_TRAP` with `ImportError` for the new module |
| Equivalent generated single-file report | Stock, explicitly supplied namespaces | Exact JSON, 17,945,215 fuel |
| Same ordinary `report.py`, no supplied module files | Frozen proof using normal nested imports | Same JSON in two fresh runs, 17,029,345 fuel each |

The reports had a 9 MiB logical envelope, zero storage, `filesystem="none"`,
and the literal 100 million default fuel. A separate call through the
checked-in [manifest](../research/python-module-freeze/report.toybox)
returned exactly the same JSON and fuel. These are budget checks, not
an attribution of speed or memory savings. The known CSV/JSON built-ins
also returned the same control output in both guest variants.

An ordinary adjacent host module, a module placed only on the supplied
host `PYTHONPATH`, and even a benign file explicitly written and read in
the private guest VFS all stayed unavailable to normal import. The VFS
test alone used 10 MiB logical and 4 KiB private storage. Asking for that
storage at 9 MiB did not leave the minimum linear memory and was refused
before execution. The other negatives checked out-of-range temperatures,
row count, a tiny fuel grant, too little logical memory and unset,
relative or missing Wasm overrides on Slim. No invalid case produced
a normal report.

The independent harness uses exact known artifacts and fails before
running if any pin differs:

```sh
python3 scripts/check-python-module-proof.py \
  --binary /path/to/exact/static-slim/toyboxes \
  --candidate "$work/module-proof.wasm" \
  --build-record research/python-module-freeze/build-proof.json \
  --abi-record research/python-module-freeze/abi-proof.json
```

## What this does not support

There is no `pip`, PyPI, arbitrary per-job module discovery, host package
directory, `.pyc` loading, dynamic extension, network, TLS or Discord
application support. Host and private guest files remain data, not
automatically imported code. We did not expand the OS callback or
evaluate reload, packages, import hooks, general CPython module behavior,
or use of modules from third parties.

If multiple independent libraries later justify a general design, start
with an explicitly reviewed manifest of immutable source names and
digests, per-module/aggregate caps, separate namespaces and defined
package/missing/initialization semantics. Before enabling it, prove that
source resolution and all parsing stay in the metered guest and no
search path, installer or host filesystem fallback is introduced.
