;; Apply a fixed-point calibration and clamp to the reporting range.
;; run(reading, adjustment), each input in [-1000000, 1000000].
(module
  (func (export "run") (param i32 i32) (result i32)
    (local i32)
    local.get 0
    i32.const -1000000
    i32.lt_s
    local.get 0
    i32.const 1000000
    i32.gt_s
    i32.or
    local.get 1
    i32.const -1000000
    i32.lt_s
    i32.or
    local.get 1
    i32.const 1000000
    i32.gt_s
    i32.or
    if
      unreachable
    end

    local.get 0
    i32.const 37
    i32.mul
    local.get 1
    i32.const 11
    i32.mul
    i32.add
    i32.const 16
    i32.div_s
    local.set 2

    local.get 2
    i32.const 100000
    i32.gt_s
    if (result i32)
      i32.const 100000
    else
      local.get 2
      i32.const -100000
      i32.lt_s
      if (result i32)
        i32.const -100000
      else
        local.get 2
      end
    end))
