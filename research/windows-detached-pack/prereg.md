# Exact original detached PocketPy report on Windows x64 Slim

This is a one-shot compatibility check, not a build, runtime change,
platform/resource capability expansion, timing or RAM study. Native
Windows ordinary archive smoke in 49983045533 tested Slim without
the detached interpreter; the detached Pack 1 validation from that
run reports `native_slim_runs: []`. Earlier Windows first-run review
49884138228 tested managed Wasm and diagnostics, not this pairing.
Previous actual detached Python guide tests ran Linux. No same-pair
native Windows evidence found. This development environment is Linux;
static and parser checks are evidence for staging only.

## Exact artifacts (one source and run)

Exact public source 9ccf4a2c2d19941fb60e67e926baffef5f2c81a8, Actions
run 49983045533. Both actual hosted job logs verify that checkout.
Use read-only exact retrieval after metadata (ID, name, source/run,
size, full digest, not expired, still within retention), HTTPS only,
before execution. Do not rebuild, fetch arbitrary code, substitute
another archive or upload any asset. A workflow run or time-limited
link alone is not proof of execution.

- Windows x86-64 MSVC artifact 17084148473, job 154071746799. Outer
  7,337,895 B SHA-256
  78431ae4494d9fd8d238ae4e644c459c93859a2624a379a461c8d3d9e086c2cd.
  Retention ends 2026-12-31 05:30:27 UTC. Select only original
  3,482,729 B Windows Slim inner archive SHA
  2b8774e9a07bf84db1c7cf9b2c952a4c3d7055a9132e9f6176109fea87029e82.
  Exact x64 PE32+ 1,584,640 B SHA
  43ab3fd2e62cfc7b0d7f451a5caf00f3d3cba4adbcd261d2122078949551f9b4.
  Check expected maps/types and package, source/build, sidecar, size
  and PE headers; never run the Default binary in the outer wrapper.
- Same-run detached original Pack 1 artifact 17083402548, job
  154069064404. Outer 414,451 B SHA
  3f1ec4036536423dacfa2553fea9f47451b1494798f8e8363fa91fb15828f607.
  Retention ends 2026-12-31 05:23:15 UTC. 413,999-byte canonical ZIP
  SHA 3efa5e0ca714d9299453b9ede10b28fa683a614fbfefa353cb375423914526bd
  with exact 19-member index and sidecar; reviewed guest 370,569 B
  SHA f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c.
  Run only Pack's exact `examples/report.toybox` (6709e1d9…) and
  `examples/main.py` (177b846f…), not copies from the Windows package.
  Neither rules nor sample names are user-supplied. Write only selected
  verified regular-file paths to fresh owned scratch, not indiscriminate
  archive extraction. Matching digests do not replace trusted origin.

## One native Windows launch, only after root authorizes publication

One dedicated push job on `review/windows-detached-pack-check` with
Windows Server 2022 x64, no guest or host privileges added. Read-only
workflow permissions; token used only by trusted exact artifact fetch,
not passed to the portable verification or native child. No automatic
fallback or repeated launch. Ordinary CI retains its triggers except
for this exact proof branch. No automatic distribution, other platform
matrix, external service test or measurement instrumentation.

Run `toyboxes.exe run report.toybox --json` in a fresh private, space-
containing local working directory with trusted filenames; supply
explicit absolute `TOYBOXES_PYTHON` to the exact guest, fresh absent
`TOYBOXES_HOME`, closed stdin, no shell and a controlled environment
(SystemRoot/WINDIR when required; no token, inherited Python override
or usable PATH). Keep Pack's original 32 MiB logical memory, 32 KiB
private storage, default 250 millicores/100,000,000 fuel, private RAM
VFS, network denied, `LIMIT="34"` and unchanged executable/guest.
Accept exit 0, stderr empty, one exact successful named `report`
with integer billed 15,560,953 and log `Above 34 : [37]\n`
(the LF is literal after JSON decoding; the outer JSON framing may
use one LF or CRLF). No extra result/data or error. No host report
or catalog and immutable verified inputs before and after. Bound
capture size and use only an ordinary deadline, not a timing
observation. Persist bounded path-free receipt before assertions;
no raw paths/tokens/private logs in output. Any provenance, expiry,
launch, output, fuel or state discrepancy is no-go, not an assumed
native result. Emit a final unique verified marker only after all
conditions, binding review SHA, source run/archive and exact report
identities. No provider, user device, other OS/arch, AS/RSS or general
CPython/pip/Discord compatibility claim. No replacement run from
another source if the exact artifacts expire or cannot be accessed.
