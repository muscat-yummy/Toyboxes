# ToyBoxes の使い方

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
