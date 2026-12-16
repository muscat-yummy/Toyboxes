# ToyBoxes の使い方

[実測・未検証の一覧](acceptance.md)に、配布ZIPとホスト別の確認結果があります。
Altare実機、CPython互換、Discordボットの動作は確認できていません。

## ZIP から実行する

対応するバイナリ ZIP がある場合は、Rust・Cargo・ホストの Python を入れずに使えます。
環境に合うファイルを選び、信頼できる配布元の `.zip.sha256` と照合してから、自分のフォルダに展開します。
ZIP のビルド対象は Windows x64、Apple Silicon の macOS、glibc を使う Linux x86-64 です。
Linux x86-64 で glibc がない場合は、配布されていれば静的リンク版
`-x86_64-unknown-linux-musl-slim.zip` を選びます。Python 実行環境は内蔵しません。
Alpine や個別のホスティング先での動作を保証するものではありません。

展開した中の `bin` と `examples` が並んでいるフォルダで実行します。

Windows PowerShell:

```powershell
.\bin\toyboxes.exe --version
.\bin\toyboxes.exe run examples/hello.wasm
```

Linux・macOS:

```sh
./bin/toyboxes --version
./bin/toyboxes run examples/hello.wasm
```

`Hello, ToyBoxes!` と表示されれば実行成功です。展開で実行権限が消えた場合は
`chmod u+x ./bin/toyboxes` を実行します。実行が禁止された保存先では権限を付けても起動できません。
`-slim` は Python 実行環境を内蔵しない版です。[ZIP の選び方・チェックサムの照合方法](install.md)も参照してください。

以下の例で `toyboxes` が見つからない場合は、展開した `bin` を PATH に追加するか、
上と同じように実行ファイルのパスを指定してください。

## ソースからインストールする

Rust 1.90 以降と Cargo がある環境で、ソースの `Cargo.toml` があるディレクトリに移動し、次を実行します。

```sh
cargo install --locked --path .
toyboxes run examples/hello.wasm
```

`Hello, ToyBoxes!` と表示されれば実行成功です。`toyboxes` が見つからない場合は、
`~/.cargo/bin`（Windows では通常 `%USERPROFILE%\.cargo\bin`）が PATH に入っているか確認してください。
インストールせずに試すなら、リポジトリ内で `cargo run --locked -- run examples/hello.wasm` を実行します。

ホスティング先に Rust を追加できない場合は、OS・CPU・システムライブラリが合う別のマシンで
`cargo build --release --locked` を実行します。`target/release/toyboxes`
（Windows では `toyboxes.exe`）と実行対象のファイルを移してください。

## Python を試す

```sh
toyboxes run examples/python/main.py --memory 64MiB
```

標準ビルドの Python 実行環境は WebAssembly 版の PocketPy です。CPython とは互換性に差があり、
pip、asyncio、TCP、TLS、WebSocket、discord.py は利用できません。
失敗してもホストの Python を起動しません。詳細は[対応状況](languages.md)を参照してください。

```sh
toyboxes run examples/python/csv-report.toybox
```

この例は `csv.reader` でカンマを含む引用欄や複数行のフィールドを読み、温度を表示します。
論理メモリ枠は 9 MiB です。CSV の書き出しや CPython の標準ライブラリ全体には対応していません。

## SDK 限定の通信実験

[接続済みソケットの受け渡し](connected.md)は、Rust ホストが専用の接続を
明示的に渡す場合だけ利用できます。既定では無効です。CLI、Python、設定ファイルから
有効にすることはできません。Windows では UDP の受信権限を指定すると拒否します。

## 同じプールで管理する

新規または空の専用ディレクトリを使います。自分だけが書き込めるローカルの保存先を指定してください。
保存先は作業ディレクトリ内の `.toyboxes` です。別の場所から同じプールを使うには、
環境変数 `TOYBOXES_HOME` に同一の絶対パスを設定します。

```sh
toyboxes check-config examples/hello.toybox
toyboxes init --memory 256MiB --cpu 0.5core
toyboxes create examples/hello.toybox
toyboxes start hello
toyboxes logs hello
toyboxes list
toyboxes stats --json
toyboxes remove hello
```

- `check-config` は設定と実行ファイルのパスを確認します。プログラムの検証や実行、プールの作成はしません。
- `init` はプールごとに一度だけ実行します。`create` は設定の登録で、実行は `start` です。
- `start` は実行が終わるまで戻りません。実行中に止める場合は別のターミナルから `toyboxes stop 名前` を実行します。
- `.toybox` は TOML です。最低限 `entry = "hello.wasm"` だけで、同じフォルダにあるファイルを指定できます。
- `--cpu` は実行予算の配分に使い、`--fuel` で実行全体の上限を指定します。CPU 使用率やプロセス全体のメモリに対する OS の強制制限ではありません。
- ゲストにはホストのファイルやネットワークを公開しません。設定・実行ファイル・保存先の管理はホスト側の責任です。環境変数やログには秘密情報を含めないでください。

[コマンド・設定・エラー一覧](cli.md) / [Rust SDK](sdk.md) / [セキュリティ上の制約](../SECURITY.md) /
[検証環境](audit.md) / [実測結果](benchmarks.md)
