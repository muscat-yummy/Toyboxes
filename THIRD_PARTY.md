# Third-party Rust dependencies

ToyBoxes code is MIT. Dependencies retain their own terms. Include
[the notices](THIRD_PARTY_NOTICES.txt) when redistributing. This inventory
covers all 40 non-workspace packages in Cargo.lock across every target,
including development and build dependencies; not all are linked in the CLI.
The [Python runtime notices](runtimes/python/licenses/) cover the embedded
interpreter separately. This inventory excludes OS libraries, the system
toolchain and user-supplied payloads.

Generated with Python 3.11+ and Cargo: `cargo fetch --locked`, then
`python3 scripts/audit-licenses.py --write`. Review changed package sources and
notices before merging. CI omits `--write` and rejects unknown terms, non-registry
dependencies and stale files. This check reads declared licenses, not every line
of third-party code. Copies for omitted workspace-root license texts come from
[Wasmi](https://github.com/wasmi-labs/wasmi/blob/73043945031ca07ab283bcad9d0d45c0c01cb4c7/LICENSE-MIT) and [wasm-tools](https://github.com/bytecodealliance/wasm-tools/blob/e66235859a6ec0502bf6f9dcc358953eda4cafcc/LICENSE-MIT).

| Crate | Version | Declared | Selected |
| --- | --- | --- | --- |
| [bitflags](https://crates.io/crates/bitflags/2.13.2) | 2.13.2 | MIT OR Apache-2.0 | MIT |
| [bumpalo](https://crates.io/crates/bumpalo/3.20.4) | 3.20.4 | MIT OR Apache-2.0 | MIT |
| [equivalent](https://crates.io/crates/equivalent/1.0.3) | 1.0.3 | Apache-2.0 OR MIT | MIT |
| [foldhash](https://crates.io/crates/foldhash/0.1.5) | 0.1.5 | Zlib | Zlib |
| [hashbrown](https://crates.io/crates/hashbrown/0.15.5) | 0.15.5 | MIT OR Apache-2.0 | MIT |
| [hashbrown](https://crates.io/crates/hashbrown/0.17.2) | 0.17.2 | MIT OR Apache-2.0 | MIT |
| [indexmap](https://crates.io/crates/indexmap/2.15.0) | 2.15.0 | Apache-2.0 OR MIT | MIT |
| [itoa](https://crates.io/crates/itoa/1.0.19) | 1.0.19 | MIT OR Apache-2.0 | MIT |
| [leb128fmt](https://crates.io/crates/leb128fmt/0.1.0) | 0.1.0 | MIT OR Apache-2.0 | MIT |
| [libm](https://crates.io/crates/libm/0.2.16) | 0.2.16 | MIT | MIT |
| [memchr](https://crates.io/crates/memchr/2.8.4) | 2.8.4 | Unlicense OR MIT | MIT |
| [proc-macro2](https://crates.io/crates/proc-macro2/1.0.107) | 1.0.107 | MIT OR Apache-2.0 | MIT |
| [quote](https://crates.io/crates/quote/1.0.47) | 1.0.47 | MIT OR Apache-2.0 | MIT |
| [semver](https://crates.io/crates/semver/1.0.28) | 1.0.28 | MIT OR Apache-2.0 | MIT |
| [serde](https://crates.io/crates/serde/1.0.230) | 1.0.230 | MIT OR Apache-2.0 | MIT |
| [serde_core](https://crates.io/crates/serde_core/1.0.230) | 1.0.230 | MIT OR Apache-2.0 | MIT |
| [serde_derive](https://crates.io/crates/serde_derive/1.0.230) | 1.0.230 | MIT OR Apache-2.0 | MIT |
| [serde_json](https://crates.io/crates/serde_json/1.0.157) | 1.0.157 | MIT OR Apache-2.0 | MIT |
| [serde_spanned](https://crates.io/crates/serde_spanned/1.1.3) | 1.1.3 | MIT OR Apache-2.0 | MIT |
| [spin](https://crates.io/crates/spin/0.9.9) | 0.9.9 | MIT | MIT |
| [string-interner](https://crates.io/crates/string-interner/0.19.0) | 0.19.0 | MIT/Apache-2.0 | MIT |
| [syn](https://crates.io/crates/syn/3.0.10) | 3.0.10 | MIT OR Apache-2.0 | MIT |
| [toml](https://crates.io/crates/toml/1.2.3+spec-1.1.0) | 1.2.3+spec-1.1.0 | MIT OR Apache-2.0 | MIT |
| [toml_datetime](https://crates.io/crates/toml_datetime/1.1.3+spec-1.1.0) | 1.1.3+spec-1.1.0 | MIT OR Apache-2.0 | MIT |
| [toml_parser](https://crates.io/crates/toml_parser/1.1.7+spec-1.1.0) | 1.1.7+spec-1.1.0 | MIT OR Apache-2.0 | MIT |
| [toml_writer](https://crates.io/crates/toml_writer/1.2.0+spec-1.1.0) | 1.2.0+spec-1.1.0 | MIT OR Apache-2.0 | MIT |
| [unicode-ident](https://crates.io/crates/unicode-ident/1.0.27) | 1.0.27 | (MIT OR Apache-2.0) AND Unicode-3.0 | MIT AND Unicode-3.0 |
| [unicode-width](https://crates.io/crates/unicode-width/0.2.3) | 0.2.3 | MIT OR Apache-2.0 | MIT |
| [wasm-encoder](https://crates.io/crates/wasm-encoder/0.264.0) | 0.264.0 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | MIT |
| [wasmi](https://crates.io/crates/wasmi/2.0.6) | 2.0.6 | MIT/Apache-2.0 | MIT |
| [wasmi_collections](https://crates.io/crates/wasmi_collections/2.0.6) | 2.0.6 | MIT/Apache-2.0 | MIT |
| [wasmi_core](https://crates.io/crates/wasmi_core/2.0.6) | 2.0.6 | MIT/Apache-2.0 | MIT |
| [wasmi_ir](https://crates.io/crates/wasmi_ir/2.0.6) | 2.0.6 | MIT/Apache-2.0 | MIT |
| [wasmparser](https://crates.io/crates/wasmparser/0.228.0) | 0.228.0 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | MIT |
| [wasmparser](https://crates.io/crates/wasmparser/0.264.0) | 0.264.0 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | MIT |
| [wast](https://crates.io/crates/wast/264.0.0) | 264.0.0 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | MIT |
| [wat](https://crates.io/crates/wat/1.264.0) | 1.264.0 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | MIT |
| [winnow](https://crates.io/crates/winnow/1.0.5) | 1.0.5 | MIT | MIT |
| [winsafe](https://crates.io/crates/winsafe/0.0.29) | 0.0.29 | MIT | MIT |
| [zmij](https://crates.io/crates/zmij/1.0.23) | 1.0.23 | MIT | MIT |
