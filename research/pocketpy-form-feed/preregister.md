# PocketPy form-feed JSON export: preregistered gate

Start from ToyBoxes d1953afbdf2e386953c74518c0b1833d3ce119a5, exact
tree 6594f341ca61b7750d1f4fe7a2f1b4055a2afa51 and pinned guest f2035cbd.
The stock metered interpreter renders a form feed (U+000C) in a quoted
JSON string as a Python hex escape, which a strict JSON consumer rejects.
Its loader accepts the standard short escape but not the equivalent
Unicode escape in the two fixed literal tests. Fix only U+000C output
to use the standard short escape in JSON strings and object keys.

## Scope

An opt-in detached candidate guest only. Keep the generic Python string
repr bytes, decoder, Python APIs, other code points, numeric/float
handling, runtime adapter, CSV, build flags, versions, capabilities,
grants and product/pack bytes unchanged. Do not claim full strict JSON
or CPython compatibility; the bundled loader must not be used as a
general untrusted JSON reader. No new host parser, dependencies, JIT,
network, ambient imports, or host-file access. No timing.

## Exact gates

- Use the documented pinned PocketPy and SDK archives. Reproduce the
  immutable stock bytes. Two independent fresh candidate builds must
  be byte-identical; record exact source patch and output hashes. Keep
  unchanged five typed ToyBoxes imports, two exports, absence of
  WASI/start/custom sections, bounded module/stack/table and same
  initial memory. Reject if provenance or limits are unknown.
- With exact pinned native nonroot x86-64 GNU Slim, explicitly select
  stock/candidate via absolute detached paths. Run in owned scratch,
  empty PATH, external 128 MiB address space per child; 9 MiB logical,
  storage 0, filesystem/network deny and literal default fuel for the
  document. No provider/whole-host RAM claim.
- Actual two-page document example with one form feed, printable Unicode,
  quotes and a backslash. Stock output must fail strict host CPython JSON
  for the known invalid escape. Candidate must match strict host
  CPython re-encoding with ensure_ascii disabled on this schema and
  reconstruct exactly the original document. Guest reading its own
  emitted record must match for this trusted ordinary case. Require
  exact conversion of a form feed in an object key too.
- Ordinary unchanged-output control uses printable Unicode and typical
  short escapes plus raw Python repr compared across both artifacts.
  The existing exact examples/python/report.toybox private-file example
  must keep identical result and fit the literal default; unchanged
  control/report fuel may rise no more than 5% each, and document cases
  must finish within unchanged default. Fuel is not a CPU-speed claim.
- Independent source and ordinary CLI QA must pass. No product promotion;
  prefer no-go if exact ABI, output, ordinary round trip, default fuel or
  source parity fails. No broader parser testing or research.
