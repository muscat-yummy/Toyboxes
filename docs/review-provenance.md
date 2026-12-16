# Review artifacts and their exact test scope

This is a source and artifact index, not a release announcement. The two
static Slim review archives and the hosted static job all say
`0.1.0-alpha.1`; the name or version is not an artifact identity. Use the
inner ZIP's SHA-256 and keep its matching sidecar. The checksum checks bytes
against a trusted record; neither the checksum nor a successful CI run is a
publisher signature.

## Hosted Linux, Windows and macOS

[Actions run 49718496202](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49718496202)
completed successfully at [64f620f](https://github.com/muscat-yummy/ToyBoxes/commit/64f620f90953d3d5b3b64cebfe8a54f310a7cc2b).
The named offline SDK report step ran on Ubuntu, macOS and Windows. It
checked an exact JSON result from the shipped CRLF fixture, paths with
Unicode and spaces, a refused second write with different valid input,
and the unchanged first report. That is a source example test, not
evidence that the native CLI archives include or install that example
host program.

The package jobs separately exercised native extracted CLIs. These are
SHA-256 values of the inner package ZIPs recorded by those jobs, not
the digest returned by the GitHub artifact API for its enclosing download.

| Target | Default inner ZIP SHA-256 | Slim inner ZIP SHA-256 |
| --- | --- | --- |
| [GNU Linux x86-64](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49718496202/artifacts/16963505294) | `62c6d48c7bfc55eea801bf14d0ff1d94622015c3fc49511bfcb9aa6795d18866` | `b269fb144b12d0c82d5890c866fdaa2039145d2fac6f1eef49871f73974d3265` |
| [Windows x86-64](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49718496202/artifacts/16963006650) | `c71287067a07caff0180459d41f6682d00740681364fdf2adc1aa0959ddb6cb4` | `e07b66f962d9ea9e5f6e001b3f67dbc45845088511b8066e9669ef083d853e05` |
| [macOS arm64](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49718496202/artifacts/16963080552) | `414088c3fe312c8b726a53621538bd23bd5ad0ea5a10fea0320ac2c746ff0001` | `04aa48ae6ceb54cb5386d4c0f8207d2fa1cbafbb80adf7eb61fe98f8eee14281` |
| [Static musl Linux x86-64](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49718496202/artifacts/16963136066) | Not built | `dda5e38dd176f9fb88e2cdb9e8a879008a63d3ffd02403b15a93d757691c86bf` |

The hosted musl job also exercised extracted Slim selective stop with a
128 MiB per-process address-space cap. Its inner ZIP was **not** one of the
Alpine-tested ZIPs below. The same package version, source ancestry or
platform label is not evidence that its executable matches either one.
The collected CI job receipt did not establish its executable hash.
GitHub artifacts require appropriate access, have a 14-day retention
setting, and are not GitHub Releases.

## Exact Alpine userspace archive tests

| Artifact | Inner ZIP SHA-256 | Executable SHA-256 |
| --- | --- | --- |
| [Original static Slim](alpine-review.md) | `4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43` | `6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4` |
| [Current static Slim review](https://github.com/muscat-yummy/ToyBoxes/blob/33428c7992f6c338c725039066ea40ea2dd43729/docs/current-static-review.md) | `2c521a0b440c5f66c1944d6a895b8e9d7c994fac8a09bf6fe8b2864e05b71813` | `308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405` |

The current local archive was built from
[b9566787](https://github.com/muscat-yummy/ToyBoxes/commit/b9566787e7917637cdf1dee2f3dd10147dcc1d87).
Its separate review transport `ToyBoxes-static-slim-review-b9566787.zip`
has SHA-256 `5b2584d2e8e97233116fc3a84bb720d5c058b9ddee7ecaa774e0c3459656e0e0`;
that outer ZIP was not executed. It transports the exact new inner ZIP
and its sidecar without replacing the original artifact.

Both inner archives ran the documented lifecycle in Alpine 3.23.8
userspace on the development Linux kernel, not on a separate Alpine
kernel or on Altare. The tests ran non-root under a 128 MiB address-space
ceiling **per process**, not a combined host quota. Tests with these exact
two binaries do not transfer to the hosted inner ZIP unless the relevant
identity is separately verified. No claim covers every filesystem,
Linux distribution, older kernel or host panel.

## Optional Python assets

| Guest-only package | ZIP SHA-256 | Scope |
| --- | --- | --- |
| [PocketPy 2.2.1 Pack 1](python-pack.md) | `3efa5e0ca714d9299453b9ede10b28fa683a614fbfefa353cb375423914526bd` | Frozen reviewed PocketPy guest, operator selects its absolute path explicitly. Verified with the frozen GNU and musl Slim archive pair. The matching [hosted Pack 1 job](https://github.com/muscat-yummy/ToyBoxes/actions/runs/49718496202/artifacts/16963116309) verified the pack structure, not that independent archived Slim pair. |
| [CSV optimization r1 research](https://github.com/muscat-yummy/ToyBoxes/commit/46393898e5fcd1ac104acf1891d5b9820d86d10b) | `3eb58ecf648e0faf75992361378abc09a1b2b08300d28301a4ee1781a0a84f85` | Separate opt-in research ZIP. Not Pack 2, not a replacement for Pack 1 or the bundled interpreter. The ordinary 100-row sum fits unchanged default fuel; both versions still exhaust the richer 100-row checksum workload at that default. |

Neither asset adds CPython, pip, TLS, arbitrary networking or a working
`discord.py` deployment. Do not point a review or research artifact at an
existing provider bot to test those unmet requirements.

## Same-home handoff on the two locally reviewed static binaries

The exact old and current static executables above also shared a trusted
disposable managed home in three ordinary Linux x86-64 trials. The old
binary initialized it and wrote a greeting (70 fuel). Then each binary
owned one finite counter in that same home. Both agreed on stable
`list`, `stats` and `logs` observations. In every trial:

- Both duplicate starts were refused with `E_BUSY`, without changing the
  two running reservations. Each binary then requested a selective stop
  of the other one's counter. Both returned `E_STOPPED`; the first
  operation left the other counter running and accounting went 2 → 1 → 0.
- The harness terminated only its own separately relaunched test child.
  The other binary recovered its interrupted job and was able to restart
  it explicitly, producing `counted` at 72,000,072 fuel. Reclaiming and
  restarting was observed in both binary directions across the trials.
  The old greeting, the inactive stopped peer and all three registrations
  survived, with no remaining reservations.

Each command ran under a 128 MiB address-space cap with an empty tool
PATH as a regular user. The harness provisions its own fresh temporary
directory; it never points at existing state. A maintainer can verify the
binary hashes above after extraction and reproduce this check on Linux:

```sh
python3 scripts/check-managed-review-handoff.py \
  --old /path/to/extracted-original/toyboxes \
  --current /path/to/extracted-review/toyboxes
```

This is compatibility evidence for exactly two earlier review binaries at
the same displayed version. It is not a general upgrade, downgrade,
kernel portability, crash-durability or provider guarantee. It did not
exercise the hosted `dda5…` archive, a later source patch, or a real app's
data. The appearance of a particular row in `list` and values from a
separate `stats` call are not one atomic external snapshot.
