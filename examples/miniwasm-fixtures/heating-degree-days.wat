;; run(base, amplitude, threshold, days) -> degree-day total in tenths.
;; Temperature follows a 365-day, integer triangular seasonal model.
(module
  (func (export "run") (param i32 i32 i32 i32) (result i32)
    (local i32 i32 i32 i32 i32) ;; day, phase, triangle, deficit, total
    (if
      (i32.or
        (i32.or
          (i32.gt_u (i32.add (local.get 0) (i32.const 1000)) (i32.const 2000))
          (i32.gt_u (i32.add (local.get 2) (i32.const 1000)) (i32.const 2000)))
        (i32.or
          (i32.gt_u (local.get 1) (i32.const 1000))
          (i32.gt_u (local.get 3) (i32.const 3660))))
      (then unreachable))
    (if (i32.eqz (local.get 3)) (then (return (i32.const 0))))
    (loop (result i32)
      (local.set 5 (i32.rem_u (local.get 4) (i32.const 365)))
      (local.set 6
        (select (local.get 5) (i32.sub (i32.const 364) (local.get 5))
          (i32.le_u (local.get 5) (i32.const 182))))
      (local.set 7
        (i32.sub
          (i32.sub (local.get 2) (local.get 0))
          (i32.div_u (i32.mul (local.get 1) (local.get 6)) (i32.const 182))))
      (local.set 8
        (i32.add (local.get 8)
          (select (local.get 7) (i32.const 0)
            (i32.gt_s (local.get 7) (i32.const 0)))))
      (local.set 4 (i32.add (local.get 4) (i32.const 1)))
      (br_if 0 (i32.lt_u (local.get 4) (local.get 3)))
      (local.get 8))))
