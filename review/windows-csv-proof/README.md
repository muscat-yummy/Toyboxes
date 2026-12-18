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

The official archive was authenticated and statically extracted in
review; the Windows executable and script were not run locally. A
future exact hosted run can establish its own Windows Server and
PowerShell result, not Windows 11 hardware, other spreadsheet CSV
dialects, general Python compatibility, fuel usage or host memory.
