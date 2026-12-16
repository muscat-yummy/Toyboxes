;; SPDX-License-Identifier: MIT
;; Fixed-point sensor rate in thousandths, or a cached rate when count is zero.
;; Args: i32 sum, i32 count, i64 cached rate, i64 offset (rates in thousandths).
;; The offset below the if's operand floor stays on the stack for the final add.
;; Widening the i32 inputs leaves room for the scale and signed quotient.
;; Oracle: (count != 0 ? trunc_toward_zero((sum * 1000) / count) : cached)
;;         + offset, wrapping only the final addition as i64.
;; run(7, 3, 400, -11)          = 2322
;; run(7, 0, 400, -11)          = 389
;; run(-7, 3, 400, -11)         = -2344
;; run(-2147483648, -1, 0, 0)   = 2147483648000
(module
  (func (export "run") (param i32 i32 i64 i64) (result i64)
    local.get 3
    local.get 1
    if (result i64)
      local.get 0
      i64.extend_i32_s
      i64.const 1000
      i64.mul
      local.get 1
      i64.extend_i32_s
      i64.div_s
    else
      local.get 2
    end
    i64.add))
