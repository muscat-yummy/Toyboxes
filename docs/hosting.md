# Restricted-host acceptance test

**Provider status: not tested on Altare.** This is a procedure for a separate
test instance the operator controls. It does not require credentials, a bot
token, a network listener, package installation or an existing application.
Do not stop a shared or production instance to run it.

The separate [Linux parallel-owner study](bench-parallel-owners.md)
compares one and several foreground owners in the **same** shared pool
and checks independent admission, stop and interruption. It is local
evidence, not verification of this provider procedure.

## Environment

Use a trusted [portable ZIP](install.md) or build on a compatible machine
and transfer the executable, notices and `examples/` directory. The
[static slim x86-64 Linux package](static-host-acceptance.md) does not
need a glibc loader but still needs a suitable kernel and executable,
writable local storage. Record the tool version, binary SHA-256, target OS,
CPU architecture, system library version, effective user, provider-assigned
memory/CPU/disk and provider-reported whole-application peak. The logical pool
should leave room for the OS, interpreter and control commands. One local
filesystem must support locks and rename. Use a fresh, private working
directory. Copying just the app to a host with an incompatible libc is not a
portability test.

[Altare's Sandbox documentation](https://docs.altare.gg/sandboxes) says
`free`, `nproc` and `df` describe the node, not the assigned limits. It also
distinguishes persistent files from running processes: stopping the sandbox
ends processes and there is no systemd to relaunch them. Other hosting products
may have different process and storage semantics. Do not assume that a server
panel will restart user jobs automatically.

## CLI lifecycle, two terminals

Use the same working directory and home in both terminals. Commands below
assume a POSIX shell and the executable in the current directory. With the
default `.toyboxes` home, omit `TOYBOXES_HOME` from the environment.

1. Register two small finite jobs once. Each manifest reserves 8 MiB and one
   millicore of scheduler weight; together they fill this test pool. The
   [counter source](../examples/hosting/counter.wat) counts down and logs
   `counted`. Using a small grant here leaves time to inspect the two jobs
   before they finish; it is not a CPU utilization test.

   ```sh
   ./toyboxes init --memory 16MiB --storage 0B --cpu 0.002core
   ./toyboxes create examples/hosting/west.toybox
   ./toyboxes create examples/hosting/east.toybox
   ./toyboxes start west east --json
   ```

2. While the first terminal is running, in the second:

   ```sh
   ./toyboxes stats --json
   ./toyboxes list --json
   ./toyboxes stop west
   ./toyboxes list --json
   ./toyboxes stats --json
   ```

   Initially expect `running: 2` and 16,777,216 memory bytes reserved.
   Wait for `west` to change from `stopping` to `stopped`, while `east`
   stays `running`. The pool must now show 8,388,608 bytes and one millicore
   reserved. A premature full release, a second copy of a running box, or
   the other job stopping is a failure.

3. Run `./toyboxes stop east` and check `./toyboxes stats --json` once
   both have stopped. All used counters must be zero. The foreground
   command should exit nonzero with `E_STOPPED` for intentional cancellation.
   Do not put this test under an automatic restart-on-error loop.

4. Independently verify `./toyboxes run examples/hello.wasm --memory 8MiB --storage 0B --cpu 0.001core`.
   For a Python smoke test use a separate fresh directory without this tiny
   managed pool, or a pool sized for the Python job; the default example
   requests 250 millicores. Try `./toyboxes run examples/python/main.py --memory 32MiB`.
   A successful result demonstrates the bundled interpreter running that
   script, **not** CPython, pip, sockets or Discord compatibility.

## Provider lifecycle, separate from CLI lifecycle

If the test product has a managed startup command, set exactly **one** foreground
launch of `./toyboxes start west east --json`, in the same directory as above.
Never run `init` or `create` from this startup command. Disable independent
restart loops. On a plain Altare Sandbox without a startup manager, manually
issue that one launch after the host starts instead. Record that manual step;
it is not an automatic-restart result.

- **Start**: confirm one owner and two running names. A second start for an
  already active name must fail with `E_BUSY`.
- **Stop**: confirm no application owner remains in the provider's process
  view. On the next access, a pool previously shut down abruptly should
  reclaim abandoned leases and mark managed jobs `interrupted`. No command
  can query the pool while its entire host is powered off.
- **Restart**: if the provider preserves state and the configured startup
  command runs, expect exactly one new owner and two fresh jobs, not
  restored VM memory or private files. If the provider resets storage or
  lacks startup automation, record the limitation rather than inferring
  persistence. Verify the assigned memory and whole-app peak once more.
  Finish by stopping the test instance or jobs.

The Linux regression [tests/hosting.rs](../tests/hosting.rs) runs the real
CLI with a dedicated temporary pool, cancels one peer, terminates its own
test child and verifies recovery and relaunch. This does **not** exercise a
provider panel. See [measured workloads](benchmarks.md) and [platform status](audit.md).
