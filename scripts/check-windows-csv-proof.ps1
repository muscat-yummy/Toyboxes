# One exact, native PowerShell file-redirection witness on trusted hosted Windows.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Scratch,
    [Parameter(Mandatory)][string] $Project
)
Write-Host 'WINDOWS_CSV_PROOF_PHASE witness_entered'
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or $PSVersionTable.PSVersion -lt [version]'7.4' -or
    [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne [Runtime.InteropServices.Architecture]::X64 -or
    [Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne [Runtime.InteropServices.Architecture]::X64) {
    throw 'Native Windows x64 PowerShell 7.4 or newer required.'
}
$nativeErrorPreference = $PSNativeCommandUseErrorActionPreference
$PSNativeCommandUseErrorActionPreference = $false

$producer = '02b7b7ea703dd1f3464d5fe1958bf57a20b7190c'
$run = 50265985448
$job = 155042840311
$artifact = 17213721605
$peHash = '071201737a41583a8f509647de6a48f717c73117b0bad3f3e75a79856cae4f69'
$guideHash = '7f8348fac4c7799794751644ec190bc3bc2b29dcd3c8d306197c89f0245aad05'
$inputHash = '707c325961922820694f7bb07a5f0232864a47b303c2835477ab2945ba3a1466'
$outputHash = '41e1f97df86f42bed08ab543ed1c759e24fefd3246f61f463a68c503253184da'
$scriptHash = 'ea273c3b906531b446c8b8aa511a3b7dca704f898a593cf3f325025bd2d389ce'
$manifestHash = 'fab28d902f07661c83d7a3670e27c4cf424576173f5f77667f17c1eb2d2578d0'

function Assert-Regular {
    param([string] $Path, [bool] $Directory)
    $item = Get-Item -LiteralPath $Path -Force
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        [bool]$item.PSIsContainer -ne $Directory) {
        throw 'Unexpected file kind in the owned proof workspace.'
    }
    return $item
}

function File-Stamp {
    param([string] $Path, [int] $Cap)
    $item = Assert-Regular $Path $false
    if ($item.Length -gt $Cap) {
        throw 'Proof file exceeds its expected byte bound.'
    }
    return @{
        bytes = $item.Length
        sha256 = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
        mtime = $item.LastWriteTimeUtc.Ticks
        attrs = [int]$item.Attributes
    }
}

function Same-Stamp {
    param([hashtable] $Left, [hashtable] $Right)
    return $Left.bytes -eq $Right.bytes -and $Left.sha256 -ceq $Right.sha256 -and
        $Left.mtime -eq $Right.mtime -and $Left.attrs -eq $Right.attrs
}

function Add-Receipt {
    param([IO.FileStream] $Stream, [hashtable] $Record)
    $line = [Text.Encoding]::ASCII.GetBytes(($Record | ConvertTo-Json -Compress -Depth 5) + "`n")
    if ($line.Length -gt 1024 -or $Stream.Length + $line.Length -gt 8192) {
        throw 'Proof receipt exceeds its byte bound.'
    }
    $Stream.Write($line, 0, $line.Length)
    $Stream.Flush($true)
}

function Assert-OwnedProfile {
    param([string] $Path, [string] $OwnerSid)
    $null = Assert-Regular $Path $true
    $acl = Get-Acl -LiteralPath $Path
    if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $OwnerSid) {
        throw 'Profile or proof directory owner is not the active account.'
    }
    $trusted = @($OwnerSid, 'S-1-5-18', 'S-1-5-32-544')
    $mutate = [Security.AccessControl.FileSystemRights]'Write, Delete, DeleteSubdirectoriesAndFiles, ChangePermissions, TakeOwnership'
    foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq [Security.AccessControl.AccessControlType]::Allow -and
            -not ($rule.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly) -and
            ($rule.FileSystemRights -band $mutate) -and $rule.IdentityReference.Value -notin $trusted) {
            throw 'Profile or proof directory permits writes by an unexpected principal.'
        }
    }
}

function Assert-Ancestry {
    param([string] $Path)
    $prefixes = [Collections.Generic.Stack[string]]::new()
    for ($part = $Path; $null -ne $part -and $part -ne ''; $part = [IO.Path]::GetDirectoryName($part)) {
        $prefixes.Push($part)
    }
    while ($prefixes.Count -gt 0) {
        $null = Assert-Regular ($prefixes.Pop()) $true
    }
}

Write-Host 'WINDOWS_CSV_PROOF_PHASE platform_ready'
$scratchRoot = [IO.Path]::GetFullPath($Scratch)
$runnerTemp = [IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\')
if ($scratchRoot -notmatch '^[A-Za-z]:\\' -or
    [IO.Path]::GetDirectoryName($scratchRoot) -ine $runnerTemp) {
    throw 'Proof requires an owned ordinary drive directory directly under runner temp.'
}
$null = Assert-Regular $scratchRoot $true
$null = Assert-Regular $runnerTemp $true
Write-Host 'WINDOWS_CSV_PROOF_PHASE archive_volume_check'
try {
    $archiveDrive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($scratchRoot))
    if ($archiveDrive.DriveType -ne [IO.DriveType]::Fixed) {
        Write-Host 'WINDOWS_CSV_PROOF_FILESYSTEM role=archive fixed=false format=not_checked'
    } else {
        $archiveFormat = switch ($archiveDrive.DriveFormat) {
            'NTFS' { 'ntfs' }
            'ReFS' { 'refs' }
            default { 'other' }
        }
        Write-Host "WINDOWS_CSV_PROOF_FILESYSTEM role=archive fixed=true format=$archiveFormat"
    }
} catch {
    Write-Host 'WINDOWS_CSV_PROOF_FILESYSTEM role=archive fixed=unknown format=unknown'
}
Write-Host 'WINDOWS_CSV_PROOF_PHASE profile_check'
$profileValue = [Environment]::GetFolderPath(
    [Environment+SpecialFolder]::UserProfile, [Environment+SpecialFolderOption]::DoNotVerify
)
if ($profileValue -notmatch '^[A-Za-z]:\\') { throw 'User profile must be an ordinary absolute drive path.' }
$profileRoot = [IO.Path]::GetFullPath($profileValue).TrimEnd([IO.Path]::DirectorySeparatorChar)
$drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($profileRoot))
if ($drive.DriveType -ne [IO.DriveType]::Fixed) {
    Write-Host 'WINDOWS_CSV_PROOF_FILESYSTEM role=profile fixed=false ntfs=not_checked'
    throw 'Proof profile requires a fixed local NTFS drive.'
}
$ntfs = $drive.DriveFormat -ieq 'NTFS'
Write-Host ("WINDOWS_CSV_PROOF_FILESYSTEM role=profile fixed=true ntfs={0}" -f $ntfs)
if (-not $ntfs) { throw 'Proof profile requires a fixed local NTFS drive.' }
Write-Host 'WINDOWS_CSV_PROOF_PHASE profile_ancestry_owner_check'
Assert-Ancestry $profileRoot
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
try { $ownerSid = $identity.User.Value } finally { $identity.Dispose() }
Assert-OwnedProfile $profileRoot $ownerSid
Write-Host 'WINDOWS_CSV_PROOF_PHASE profile_ready'
$checkout = [IO.Path]::GetFullPath($Project)
$exe = Join-Path $scratchRoot 'toyboxes.exe'
$guide = Join-Path $checkout 'docs/csv-file-report.md'
$recipeRoot = Join-Path $checkout 'examples/python'
$sourceFiles = @{
    'spending-summary.py' = @{ bytes = 2683; sha256 = $scriptHash }
    'spending-summary.toybox' = @{ bytes = 184; sha256 = $manifestHash }
    'spending-sample.csv' = @{ bytes = 125; sha256 = $inputHash }
}
$exeBefore = File-Stamp $exe 2003456
$guideBefore = File-Stamp $guide 16384
if ($exeBefore.bytes -ne 2003456 -or $exeBefore.sha256 -cne $peHash -or
    $guideBefore.sha256 -cne $guideHash) {
    throw 'Exact executable or guide identity mismatch.'
}
$sourceBefore = @{}
foreach ($name in $sourceFiles.Keys) {
    $stamp = File-Stamp (Join-Path $recipeRoot $name) $sourceFiles[$name].bytes
    if ($stamp.bytes -ne $sourceFiles[$name].bytes -or $stamp.sha256 -cne $sourceFiles[$name].sha256) {
        throw 'Exact source fixture identity mismatch.'
    }
    $sourceBefore[$name] = $stamp
}
Write-Host 'WINDOWS_CSV_PROOF_PHASE fixture_pins_verified'
$runDir = Join-Path $profileRoot ('toyboxes-csv-' + [Guid]::NewGuid().ToString('N'))
$receipt = Join-Path $runDir 'csv-proof.jsonl'
$stream = $null
$subreport = $null
$owned = $false
$pass = $false
$priorHome = [Environment]::GetEnvironmentVariable('TOYBOXES_HOME')
$priorPython = [Environment]::GetEnvironmentVariable('TOYBOXES_PYTHON')
$priorPath = [Environment]::GetEnvironmentVariable('PATH')
try {
    if (Test-Path -LiteralPath $runDir) { throw 'Owned proof directory already exists.' }
    $null = New-Item -ItemType Directory -Path $runDir -ErrorAction Stop
    $owned = $true
    Write-Host 'WINDOWS_CSV_PROOF_PHASE child_owner_check'
    Assert-OwnedProfile $runDir $ownerSid
    $stream = [IO.File]::Open($receipt, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
    Write-Host 'WINDOWS_CSV_PROOF_PHASE owned_child_ready'
    $copies = @{}
    foreach ($name in $sourceFiles.Keys) {
        $dest = Join-Path $runDir $name
        [IO.File]::Copy((Join-Path $recipeRoot $name), $dest, $false)
        $stamp = File-Stamp $dest $sourceFiles[$name].bytes
        if ($stamp.bytes -ne $sourceFiles[$name].bytes -or $stamp.sha256 -cne $sourceFiles[$name].sha256) {
            throw 'Private fixture copy mismatch.'
        }
        $copies[$name] = $stamp
    }
    $manifest = Join-Path $runDir 'spending-summary.toybox'
    $inputPath = Join-Path $runDir 'spending-sample.csv'
    $out = Join-Path $runDir 'summary.csv'
    $err = Join-Path $runDir 'stderr.txt'
    $home = Join-Path $runDir 'unused pool'
    foreach ($path in @($out, $err, $home)) {
        if (Test-Path -LiteralPath $path) { throw 'Expected absent owned output path.' }
    }
    $env:TOYBOXES_HOME = $home
    Remove-Item Env:TOYBOXES_PYTHON -ErrorAction SilentlyContinue
    Remove-Item Env:PATH -ErrorAction SilentlyContinue
    Write-Host 'WINDOWS_CSV_PROOF_PHASE fixtures_copied'
    Add-Receipt $stream @{phase='attempt';case='one-fixed-csv';producer=$producer;run=$run;job=$job;artifact=$artifact;pe=$peHash;input=$inputHash;guide=$guideHash}
    Write-Host 'WINDOWS_CSV_PROOF_PHASE native_attempt'
    try {
        & $exe run $manifest --input-file $inputPath --output-stdout > $out 2> $err
        $status = $LASTEXITCODE
    } catch {
        Add-Receipt $stream @{phase='result';launcher_failure=$true;pass=$false}
        Write-Host 'WINDOWS_CSV_PROOF_RESULT launcher_failure=true pass=false'
        throw 'Native CSV launch did not return normally; inspect the bounded receipt.'
    }

    $want = [Text.Encoding]::ASCII.GetBytes("category,total_yen,entries`nfood,1550,2`ntravel,540,1`noffice,980,1`n")
    $outActual = $null
    $errLength = $null
    $unchanged = $false
    $exact = $false
    try {
        $outActual = File-Stamp $out 4096
        $errLength = (File-Stamp $err 4096).bytes
        $exact = $outActual.bytes -eq 65 -and $outActual.sha256 -ceq $outputHash -and
            [Convert]::ToHexString([IO.File]::ReadAllBytes($out)) -ceq [Convert]::ToHexString($want)
        $unchanged = -not (Test-Path -LiteralPath $home) -and
            (Same-Stamp $exeBefore (File-Stamp $exe 2003456)) -and
            (Same-Stamp $guideBefore (File-Stamp $guide 16384))
        $expectedNames = @($sourceFiles.Keys) + @('summary.csv','stderr.txt','csv-proof.jsonl')
        $observedNames = @(Get-ChildItem -LiteralPath $runDir -Force | ForEach-Object { $_.Name })
        $unchanged = $unchanged -and $observedNames.Count -eq $expectedNames.Count -and
            -not (Compare-Object -ReferenceObject $expectedNames -DifferenceObject $observedNames -CaseSensitive)
        foreach ($name in $sourceFiles.Keys) {
            $unchanged = $unchanged -and
                (Same-Stamp $copies[$name] (File-Stamp (Join-Path $runDir $name) $sourceFiles[$name].bytes)) -and
                (Same-Stamp $sourceBefore[$name] (File-Stamp (Join-Path $recipeRoot $name) $sourceFiles[$name].bytes))
        }
    } catch {
        $unchanged = $false
    }
    $pass = $status -eq 0 -and $errLength -eq 0 -and $exact -and $unchanged
    $outBytes = if ($null -ne $outActual) { $outActual.bytes } else { $null }
    $outSha = if ($null -ne $outActual) { $outActual.sha256 } else { $null }
    $safeResult = @{phase='result';status=$status;stdout_bytes=$outBytes;stdout_sha256=$outSha;stderr_bytes=$errLength;exact=$exact;unchanged=$unchanged;pass=$pass}
    Add-Receipt $stream $safeResult
    Write-Host ('WINDOWS_CSV_PROOF_RESULT ' + ($safeResult | ConvertTo-Json -Compress))
    if (-not $pass) { throw 'Native CSV gate failed; inspect the bounded path-free receipt.' }
} finally {
    [Environment]::SetEnvironmentVariable('TOYBOXES_HOME', $priorHome)
    [Environment]::SetEnvironmentVariable('TOYBOXES_PYTHON', $priorPython)
    [Environment]::SetEnvironmentVariable('PATH', $priorPath)
    $PSNativeCommandUseErrorActionPreference = $nativeErrorPreference
    try {
        if ($null -ne $stream) {
            if ($pass) { Add-Receipt $stream @{phase='checked';executions=1} }
            $stream.Dispose()
            $stream = $null
            $subreport = (File-Stamp $receipt 8192).sha256
            Write-Host "WINDOWS_CSV_PROOF_SUBREPORT sha256=$subreport"
        }
    } finally {
        if ($null -ne $stream) { $stream.Dispose() }
        if ($owned) {
            Write-Host 'WINDOWS_CSV_PROOF_PHASE child_cleanup_check'
            if ([IO.Path]::GetDirectoryName($runDir) -ine $profileRoot -or
                [IO.Path]::GetFileName($runDir) -cnotmatch '^toyboxes-csv-[0-9a-f]{32}$') {
                throw 'Wrong local cleanup root.'
            }
            Assert-Ancestry $profileRoot
            Assert-OwnedProfile $profileRoot $ownerSid
            Assert-OwnedProfile $runDir $ownerSid
            $entries = @(Get-ChildItem -LiteralPath $runDir -Force)
            $known = @($sourceFiles.Keys) + @('summary.csv','stderr.txt','csv-proof.jsonl')
            foreach ($entry in $entries) {
                if ($entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                    $entry.Name -cnotin $known) {
                    throw 'Refusing to recurse into unexpected proof state.'
                }
            }
            foreach ($entry in $entries) { Remove-Item -LiteralPath $entry.FullName -Force }
            Remove-Item -LiteralPath $runDir -Force
            if (Test-Path -LiteralPath $runDir) { throw 'Owned proof directory cleanup incomplete.' }
            Write-Host 'WINDOWS_CSV_PROOF_PHASE owned_child_cleaned'
        }
    }
}
if (-not $pass -or $subreport -cnotmatch '^[0-9a-f]{64}$') {
    throw 'Missing successful CSV proof.'
}
Write-Output "WINDOWS_CSV_FILE_PROOF_VERIFIED schema=1 source=$producer run=$run job=$job artifact=$artifact pe=$peHash input=$inputHash guide=$guideHash output_bytes=65 output_sha256=$outputHash executions=1 cleaned=true subreport=$subreport"
