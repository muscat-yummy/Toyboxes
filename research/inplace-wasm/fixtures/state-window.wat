;; Update a recent-reading window and return a weighted aggregate.
;; run(delta, calibration_index), delta in [-1000, 1000].
;; Index 0 uses the installed calibrator. Index 1 is deliberately empty
;; to cover the ordinary null-table trap before any state is changed.
(module
  (type (func (param i32) (result i32)))
  (memory 1 1)
  (table 2 2 funcref)

  (func (type 0) (param i32) (result i32)
    local.get 0
    i32.const 2
    i32.mul
    i32.const 1
    i32.add)
  (elem (i32.const 0) func 0)

  ;; Three little-endian i32 readings at byte offsets 0, 4 and 8.
  (data (i32.const 0) "\07\00\00\00\02\00\00\00\01\00\00\00")

  (func (export "run") (param i32 i32) (result i32)
    (local i32) ;; calibrated delta
    local.get 0
    i32.const -1000
    i32.lt_s
    local.get 0
    i32.const 1000
    i32.gt_s
    i32.or
    if
      unreachable
    end
    local.get 0
    local.get 1
    call_indirect (type 0)
    local.set 2

    ;; Shift older values right by one word. The ranges overlap.
    i32.const 4
    i32.const 0
    i32.const 8
    memory.copy

    ;; Keep the accumulating state in the unsigned 16-bit sample range.
    i32.const 0
    i32.const 4
    i32.load
    local.get 2
    i32.add
    i32.const 65535
    i32.and
    i32.store

    i32.const 0
    i32.load
    i32.const 17
    i32.mul
    i32.const 4
    i32.load
    i32.const 5
    i32.mul
    i32.add
    i32.const 8
    i32.load
    i32.add))
