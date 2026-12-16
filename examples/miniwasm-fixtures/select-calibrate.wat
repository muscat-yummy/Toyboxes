;; SPDX-License-Identifier: MIT
;; Calibrate a sensor reading in tenths of a degree Celsius.
;; Arguments: raw, offset, fallback, healthy. Local 4 holds the chosen reading.
;; corrected = signed32((raw + offset) mod 2^32)
;; chosen = corrected if healthy != 0 else fallback
;; result = min(850, max(-400, chosen))
;; run(240, 15, 100, 1) = 255
;; run(240, 15, 900, 0) = 850
;; run(-390, -20, 100, -1) = -400
;; The 20 explicit operators and outer Halt consume 21 MiniWasm fuel units.
(module
  (func (export "run") (param i32 i32 i32 i32) (result i32) (local i32)
    local.get 0
    local.get 1
    i32.add
    local.get 2
    local.get 3
    select
    local.set 4

    i32.const -400
    local.get 4
    local.get 4
    i32.const -400
    i32.lt_s
    select
    local.set 4

    i32.const 850
    local.get 4
    local.get 4
    i32.const 850
    i32.gt_s
    select))
