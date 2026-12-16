;; Read an operator-supplied batch label, store it in a guest-only file,
;; read that file at a different address and emit the retrieved bytes.
(module
  (import "toyboxes" "env" (func $env (param i32 i32 i32 i32) (result i32)))
  (import "toyboxes" "write" (func $write (param i32 i32 i32 i32) (result i32)))
  (import "toyboxes" "read" (func $read (param i32 i32 i32 i32) (result i32)))
  (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
  (memory (export "memory") 1 1)
  (data (i32.const 0) "BATCH")
  (data (i32.const 16) "batch.txt")
  (func (export "_start") (local $size i32)
    (local.set $size (call $env (i32.const 0) (i32.const 5) (i32.const 32) (i32.const 256)))
    (if (i32.lt_s (local.get $size) (i32.const 0)) (then unreachable))
    (if (i32.ne
          (call $write (i32.const 16) (i32.const 9) (i32.const 32) (local.get $size))
          (local.get $size))
      (then unreachable))
    (if (i32.ne
          (call $read (i32.const 16) (i32.const 9) (i32.const 320) (i32.const 256))
          (local.get $size))
      (then unreachable))
    (if (i32.ne (call $log (i32.const 320) (local.get $size)) (local.get $size))
      (then unreachable))))
