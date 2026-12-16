;; Signed integer rate from two readings, in whole units per interval.
;; Subtraction wraps as i32, then signed division truncates toward zero.
;; Trap on zero intervals or a quotient not representable as signed i32.
;;
;; Reference: delta = signed32((later - earlier) mod 2^32).
;; If interval is neither zero nor (-1 paired with delta = -2^31):
;;     quotient = abs(delta) // abs(interval)
;;     result = -quotient if exactly one input to division is negative,
;;              otherwise quotient.
;; run(9, 2, 3)                     = -2
;; run(-1, 28, 5)                    = 5
;; run(2147483647, -2147483648, 1)    = 1
;; run(10, 19, 0)                    traps (integer divide by zero)
;; run(0, -2147483648, -1)           traps (integer overflow)
;; locals: 0 earlier reading, 1 later reading, 2 interval
(module
  (func (export "run") (param i32) (param i32) (param i32)
    (result i32)
    local.get 1
    local.get 0
    i32.sub
    local.get 2
    i32.div_s))
