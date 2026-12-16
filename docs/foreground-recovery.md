# Foreground recovery and restart-policy scope

The CLI has explicit `start`, `stop` and `restart`; it does not
start a daemon, subscribe to a host boot event, or automatically
retry failed guests. The only accepted manifest restart policy is
`never`. Automatic restart policies and provider boot integration
remain outside the supported runtime.

For a registered job on a trusted operator-owned local filesystem,
restore an intended missing entry to its registered path before
starting or restarting it. Verify the restored artifact against
your trusted source or checksum. For a matching existing job:

```sh
toyboxes list --json
toyboxes stats --json
toyboxes restart NAME
```

The operator issues the final command. The CLI does not interpret a
new file appearing as permission to run it. When the job is active,
`restart` requests a stop and waits for that owner's release before
attempting a new foreground run. The five-second polling deadline
does not interrupt filesystem calls or lock acquisition. Admission is
checked again; another client may acquire the slot first, and the
name refers to the current registration. A wait timeout is not a
forced process kill or a hard wall-clock promise.

## What the registry does and does not pin

A registration records settings and an absolute entry pathname; it
does not copy or record a digest of guest input. A later run reopens
that path. The input loader checks the normal configured path,
file kind and size, and the guest is still checked against the
runtime profile and budgets. Those checks are not a proof of
content identity. In particular, observing that a path became
available, or hashing it before a separate open, does not pin the
bytes ultimately loaded. Keep the directory and input under the
trusted operator's control. An explicitly selected Python guest
path is also a separate trusted input; it is never a hidden
native fallback.

An ordinary missing entry fails before executing guest code.
Restoring the bytes and explicitly starting again avoids an
identity guess and releases the failed run's reservation instead
of holding it through a speculative delay.

## Feasibility decision

Do not add an entry-wait flag as a substitute for a restart
policy. Waiting for a previously missing file would save one
explicit command in the tested scenario, but would hold a scarce
reservation while no guest runs and might later open changed
bytes. The allowed registry/loader contract is unchanged. A
future automatic policy would need an explicit reviewed artifact
identity or verified bounded snapshot, plus a real reason a
failure is retryable. Preserve the owner lease rules, per-attempt
isolation, a **finite total budget** and backoff, and unambiguous
stop/timeout/recovery semantics. Do not auto-retry a fuel or
memory denial, invalid capabilities, a deliberate stop, or an
ordinary deterministic guest trap by default. Also do not retry
generic `E_IO` or `E_INTERRUPTED` automatically: those codes do not
establish whether user-visible work already happened. The catalogue
does not store cumulative attempt budgets or an exactly-once record
across host failures.

No delay option, retry loop, new on-disk field, daemon or change
to file trust assumptions was added in this checkpoint. Read the
[restricted-host procedure](hosting.md) for the separate provider
acceptance gate.

## Local feasibility check

Three fresh unprivileged Linux homes exercised the same reviewed
GNU x86-64 CLI (SHA-256
`7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86`)
and only a harness-owned copy of the checked-in greeting module.
Each process had a 128 MiB address-space ceiling. An ordinary start
while the registered entry was missing returned `E_IO` before a
guest report, recorded zero fuel and no log, and freed the whole
reservation. The harness restored the same verified bytes by a
local atomic rename. Repeated observations did not execute the job.
One explicit restart then returned exactly one greeting and 70 fuel,
with the expected terminal state and no reservations left.

```sh
python3 scripts/check-foreground-recovery.py \
  --binary /path/to/that/trusted/toyboxes --rounds 3
```

The harness's expected digest is fixture provenance, not a hash
returned or checked by ToyBoxes. The result is about this controlled
manual recovery, not automatic retry, a service latency measure, a
physical memory bound or a provider test.
