# Windows CSV file redirection witness

This isolated proof uses the unchanged stock Windows x64 MSVC Default
executable from product commit `02b7b7ea703dd1f3464d5fe1958bf57a20b7190c`,
[producer run 50265985448, job 155042840311](https://github.com/muscat-yummy/Toyboxes/actions/runs/50265985448/job/155042840311),
artifact `17213721605`. The artifact expires on January 1, 2027 at
09:39:40 UTC. A missing, expired or mismatched artifact stops the proof;
it does not select a different build.

The workflow runs only on a push to `review/windows-csv-proof` by the
approved publisher. It authenticates the original Actions wrapper,
canonical Default ZIP and native binary, then performs **one native
PowerShell 7.4+ file redirection** on a Windows Server 2022 x64 hosted
runner. It does not build, repackage, upload or use the user's device.
The command keeps stdout and stderr separate:

~~~powershell
& $exe run $manifest --input-file $inputPath --output-stdout > $out 2> $err
~~~

The fixture is exactly 125 bytes of UTF-8 with CRLF. The output oracle
is the 65-byte ASCII/LF report in the pinned
[operator guide](../../docs/csv-file-report.md), SHA-256
`41e1f97df86f42bed08ab543ed1c759e24fefd3246f61f463a68c503253184da`.
The job checks the output and exit status, empty stderr, unchanged
source and executable, absent managed home and cleanup before the final
`WINDOWS_CSV_PACKAGE_PROOF_VERIFIED` marker.

The [initial hosted attempt](https://github.com/muscat-yummy/Toyboxes/actions/runs/50285091050/job/155100863553)
passed archive verification, then failed in the witness without a
runtime receipt. It did not establish whether the guest launched.
The runner's scratch was on D:. GitHub announced a
[D: ReFS migration](https://github.com/actions/runner-images/issues/15315);
the actual failed machine's format was not logged.

The follow-up harness keeps the same official archive and executable.
Only the case files, receipt and run directory move to a fresh direct
child of the active runner's own positively checked local NTFS profile.
If that location fails the filesystem, ancestry or owner checks, the
witness stops before launching ToyBoxes. Phase records contain no paths,
raw program output, exception messages or credentials.

The follow-up has not been run. A future exact hosted result applies
only to that Windows Server and PowerShell instance, not Windows 11
hardware, broader CSV dialects or Python compatibility, fuel or host memory.
