# Registration size check without a temporary JSON buffer

Managed registration uses compact JSON to enforce a 64 KiB encoded-spec cap. The earlier check called `serde_json::to_vec` and immediately discarded the encoded bytes after reading their length. In the locked serde_json 1.0.157 implementation, `to_vec` creates a `Vec` and passes it to the same `to_writer` used by the new check. The counter accepts each full write, adds its byte length, and retains no serialized bytes. This counts UTF-8 bytes and JSON escapes exactly, rather than estimating length from the unencoded fields.

The original serializer produced **246 bytes** for the fixed-path station-settings example, matching the count in Default and Slim tests. In the earlier persistence check, the longer, 73-byte absolute entry path produced **285 bytes**. Those numbers are minimum capacities of the temporary output buffers in those examples, not measurements of memory usage. The example does not run a guest.

The serializer still runs to completion even after the count exceeds 65,536. A serializer error is still `E_STATE`. The 64-row and encoded-size checks retain the same `E_SIZE` text, with 65,536 accepted by the size check and 65,537 refused. Duplicate and capacity errors keep their order. The production diff does not touch the catalog schema, read/commit path, lock or filesystem operations, or error messages.

This replaces **only the temporary encoded Spec buffer** used for the check. Later encoding of the full catalog still allocates and still writes the same bytes. There is no measured CPU, latency, peak RSS, broad allocation, host, or portability result.

The three targeted tests passed on GNU/Linux with Rust 1.100.1, for Default and `--no-default-features` (Slim):

```sh
cargo test --offline --locked --lib managed::catalog::size_tests
cargo test --offline --locked --no-default-features --lib managed::catalog::size_tests
```

The tests compared actual catalog file bytes to the original serializer's expected bytes after successful registration. On oversize refusal, the file bytes and directory inventory stayed identical. They also verified the exact boundary, UTF-8 and escapes, and duplicate, row-cap, serialization and capacity outcomes. The Unix serializer-failure test exercises only the internal seam; that invalid path is rejected by public validation.

See the [preregistered scope](prereg.md) and `size_tests` in `src/managed/catalog_size_tests.rs`.
