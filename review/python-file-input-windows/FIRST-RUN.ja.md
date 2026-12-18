# Windows x64 で冷凍庫の測定ログを集計する

Windows x64（MSVC）向けのレビュー用ZIPです。管理者権限、Python、
Rust、リポジトリの取得は不要です。ZIPの保存先と `TEMP` には、自分が
管理するローカルNTFS上のフォルダーを使ってください。入力に使えるのは
`C:\作業\readings.bin` のような通常の絶対パスです。ネットワークドライブ、
UNC・デバイス・拡張パス、代替データストリーム、マウントの別名、
リパースポイント、クラウドのプレースホルダーは使いません。
Windowsの警告やブロックが出たら中止してください。解除操作は不要です。

## ZIPを照合して展開する

信頼できる配布元からZIPと隣の `.zip.sha256` を同じフォルダーに保存し、
そのフォルダーを通常権限のPowerShellで開きます。

~~~powershell
$root = $null
$name = 'ToyBoxes-Python-file-input-review-0019763-windows-x64'
$zip = Get-Item -LiteralPath ($name + '.zip') -ErrorAction Stop
$sidecar = Get-Content -LiteralPath ($zip.FullName + '.sha256') -Raw -ErrorAction Stop
$fields = $sidecar.Trim() -split '\s+'
$actual = (Get-FileHash -LiteralPath $zip.FullName -Algorithm SHA256 -ErrorAction Stop).Hash
if ($fields.Count -ne 2 -or $fields[0] -notmatch '^[0-9a-fA-F]{64}$' -or
    $fields[1] -cne $zip.Name -or $fields[0] -ine $actual) {
    throw 'ZIPとチェックサムが一致しません。展開しないでください。'
}
$dest = Join-Path $env:TEMP ('ToyBoxes-review-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $dest -ErrorAction Stop | Out-Null
Expand-Archive -LiteralPath $zip.FullName -DestinationPath $dest -ErrorAction Stop
$root = Join-Path $dest $name
~~~

この照合はZIP全体について行います。実行ファイルのSHA-256は同梱の
`REVIEW.json` に記載されています。チェックサムは配布元の署名の
代わりにはなりません。

## 同梱の2ファイルを集計する

展開が成功したら、同じPowerShellで次を実行します。

~~~powershell
& {
    $ErrorActionPreference = 'Stop'
    if (-not $root) { throw '先にZIPの照合と展開を完了してください。' }
    $exe = Join-Path $root 'bin\toyboxes.exe'
    $recipe = Join-Path $root 'examples\python\freezer-summary.toybox'
    $a = Join-Path $root 'examples\python\freezer-a.bin'
    $b = Join-Path $root 'examples\python\freezer-b.bin'
    $work = Join-Path $env:TEMP ('ToyBoxes-input-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    $oldHome = [Environment]::GetEnvironmentVariable('TOYBOXES_HOME', 'Process')
    $oldPython = [Environment]::GetEnvironmentVariable('TOYBOXES_PYTHON', 'Process')
    try {
        $env:TOYBOXES_HOME = Join-Path $work 'unused-pool'
        Remove-Item Env:TOYBOXES_PYTHON -ErrorAction SilentlyContinue
        & $exe run $recipe --input-file $a --json
        if ($LASTEXITCODE -ne 0) { throw 'Aの集計に失敗しました。' }
        & $exe run $recipe --input-file $b --json
        if ($LASTEXITCODE -ne 0) { throw 'Bの集計に失敗しました。' }
    } finally {
        [Environment]::SetEnvironmentVariable('TOYBOXES_HOME', $oldHome, 'Process')
        [Environment]::SetEnvironmentVariable('TOYBOXES_PYTHON', $oldPython, 'Process')
    }
}
~~~

各コマンドのJSONは `ok: true` になり、`data[0].logs` に次の集計が
改行付きで入ります。A、Bの順です。

~~~text
{"samples":6,"warm_samples":2,"min_tenths":-200,"max_tenths":-160,"sum_tenths":-1093}
{"samples":6,"warm_samples":3,"min_tenths":-200,"max_tenths":-160,"sum_tenths":-1081}
~~~

各ファイルは、0.1 ℃単位の符号付き16ビット・リトルエンディアンの
測定値6件です。Bは最後の値だけ異なります。ゲストは指定ファイルの内容を
私有ファイル `input` として読みます。元のファイルは変更しません。
既存のプールは使わず、PowerShellの環境変数は実行後に戻します。

検証した構成は同梱の記録を参照してください。実機のWindows 11や
OSによるプロセス資源制限を確認した手順ではありません。
