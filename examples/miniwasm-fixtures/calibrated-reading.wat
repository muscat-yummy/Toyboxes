;; A health flag selects live calibration or an already-calibrated reading.
;; run(raw, cached, offset, healthy): add offset on either path.
(module
  (func (export "run") (param i64 i64 i64 i32) (result i64)
    local.get 2
    block (result i64)
      block
        local.get 1
        local.get 3
        i32.eqz
        br_if 1
        drop
      end
      local.get 0
      i64.const 3
      i64.mul
    end
    i64.add))
