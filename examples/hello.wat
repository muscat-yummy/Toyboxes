(module
  (import "toyboxes" "log" (func (param i32 i32) (result i32)))
  (memory (export "memory") 1 1)
  (data (i32.const 0) "Hello, ToyBoxes!\0a")
  (func (export "_start")
    (drop (call 0 (i32.const 0) (i32.const 17)))))
