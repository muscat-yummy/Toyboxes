# Publish one offline CSV summary

This Rust SDK example reads a small CSV, runs a first-party Python script in
ToyBoxes, then publishes one JSON file. It does not use a managed home, install
a package, contact a service, watch for changes or retry failures.

From the root of a trusted checkout, with the default embedded PocketPy
feature (POSIX shell):

```sh
work=$(mktemp -d /tmp/toyboxes-report.XXXXXXXX)
cargo run --locked --example produce_report -- examples/offline-report/input.csv "$work/summary.json"
cat "$work/summary.json"
```

The fixture uses CRLF, a station name with a comma, Japanese text and doubled
quotes. The output is:

```json
{"count":3,"sum":54,"min":-4,"max":31}
```

The build may fetch locked Cargo dependencies if they are not cached. With a
prepared cache, add `--offline` after `--locked`. Running the report does not
require network access or an installed Python. Use this example from the
checkout; the executable expects its reviewed guest script there.

Choose a new destination for another run. The destination directory must
already exist, be private to the operator, and be on a local filesystem that
supports hard links. The example refuses a set `TOYBOXES_PYTHON` variable,
including an empty one. The general SDK and CLI still allow an explicit
operator-selected runtime as described in [language support](languages.md);
this example fixes the runtime to the bundled one.

## Input and output contract

- Supply a regular UTF-8 CSV file, 1 to 4,096 bytes, with no NUL. The header
  must parse as `station,temperature`. Supply 1 to 32 two-column readings;
  standalone blank rows are invalid. Quoted CSV uses the bundled runtime's
  [bounded reader subset](languages.md), not every CPython dialect.
- A station name must be 1 to 64 characters and not consist only of ASCII
  spaces, tabs or newlines. A temperature is one to three ASCII digits with
  an optional leading minus sign, from −100 to 100 inclusive. This example
  has no encoding conversion, whitespace cleanup for temperatures or units
  conversion.
- Only the CSV text is passed as `CSV_TEXT`. The guest gets no input or output
  path, ambient environment, virtual files or sockets. It has a 9 MiB logical
  reservation, zero storage, 250 millicores of fuel pacing and the unchanged
  default 100 million lifetime fuel units. A CSV within the byte and row limits
  can still exhaust fuel. These limits are not a host memory or time guarantee.
- The host checks the one successful guest result and a single bounded JSON
  record, including exactly the four integer fields and their allowed ranges
  and arithmetic consistency. It serializes those values as data; the guest
  cannot choose an output path, add fields or turn text into host commands.
  These checks are not proof that an arbitrary Python script computed the
  right answer. Run the reviewed checkout with operator-controlled paths.

## Publication and recovery

The host stages the validated JSON in the output directory, syncs the staged
file, closes it, then publishes it at the chosen name with a hard link. At a
previously absent destination, readers see either no file or the complete
report. An existing file is never overwritten. A filesystem that cannot make
the link returns an error rather than falling back to a non-atomic write.

An ordinary input, runtime or publication failure does not create a new
destination file. This is not a power-loss guarantee, an exactly-once protocol
or a defense against changes in shared directories. The checkout, chosen
input and output directory must not be changed by others during the run. If
the host is interrupted, check the actual destination before retrying.
Staging cleanup is best-effort; a private temporary file may remain after
an interruption or a cleanup error. This example does not make retry decisions.

## Verify on a local Linux x86-64 host

Run the focused Rust tests, or check the actual example in a fresh temporary
directory with empty PATH, conflicting host input and a 128 MiB address-space
limit on each invocation:

```sh
cargo test --locked --example produce_report
cargo build --locked --example produce_report
binary=target/debug/examples/produce_report
python3 scripts/check-offline-report.py --binary "$binary" \
  --binary-sha256 "$(sha256sum "$binary" | awk '{print $1}')"
```

The functional check uses a trusted local build. The checksum pins the file
for this test; it is not a signature. The test cases include the exact
4,096-byte UTF-8 boundary, invalid CSV and input encodings, explicit runtime
override refusal and a pre-existing output that must remain unchanged.
This test does not verify other filesystems, platforms or provider quotas.

## Native CI workflow check

The hosted OS test matrix also builds and runs this specific SDK example,
separately from the portable CLI archive checks. It runs the shipped CSV
through the real executable, checks the exact canonical output and attempts
a second write with a *different* valid CSV. The second attempt must refuse,
leave the original report byte-for-byte unchanged and leave no staging or
managed pool data. There are no external services.

To run the same native check from a trusted checkout:

```sh
cargo build --locked --example produce_report
python3 scripts/smoke-offline-report-native.py --examples-dir target/debug/examples
```

On Windows, use the command name for your installed Python. Python only
drives the developer test; it is not a fallback runtime for the sample.
The portable hosted check measures behavior, not latency, filesystem
durability, or Linux's separate 128 MiB process-address-space test. Require
a passing named step on an exact workflow revision before claiming its
result on a hosted platform. Hosted jobs do not establish behavior on
every filesystem or device.
