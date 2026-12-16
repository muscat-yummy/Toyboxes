;; Finite local work. Small CPU shares leave time to inspect and stop a running pair.
(module
  (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
  (memory (export "memory") 1 1)
  (data (i32.const 0) "counted\0a")
  (func (export "_start") (local $remaining i32)
    i32.const 12000000
    local.set $remaining
    loop $count
      local.get $remaining
      i32.const 1
      i32.sub
      local.tee $remaining
      br_if $count
    end
    i32.const 0
    i32.const 8
    call $log
    drop))
