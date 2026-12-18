;; Six little-endian i16 freezer readings in tenths of a degree Celsius.
(module
  (import "toyboxes" "read" (func $read (param i32 i32 i32 i32) (result i32)))
  (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
  (memory (export "memory") 1 1)
  (data (i32.const 16) "input")
  (data (i32.const 32) "samples=6 warm=0 min=+000 max=+000 sum=+0000\0a")

  ;; Write a signed number into its fixed-width field.
  (func $decimal (param $start i32) (param $end i32) (param $value i32)
    (if (i32.lt_s (local.get $value) (i32.const 0))
      (then
        (i32.store8 (local.get $start) (i32.const 45))
        (local.set $value (i32.sub (i32.const 0) (local.get $value)))))
    (loop $digit
      (local.set $end (i32.sub (local.get $end) (i32.const 1)))
      (i32.store8 (local.get $end)
        (i32.add (i32.const 48) (i32.rem_u (local.get $value) (i32.const 10))))
      (local.set $value (i32.div_u (local.get $value) (i32.const 10)))
      (br_if $digit (i32.gt_u (local.get $end) (i32.add (local.get $start) (i32.const 1))))))

  (func (export "_start")
    (local $at i32) (local $value i32) (local $warm i32)
    (local $min i32) (local $max i32) (local $sum i32)
    ;; Capacity 13 lets an extra byte fail the exact-size check.
    (if (i32.ne
          (call $read (i32.const 16) (i32.const 5) (i32.const 0) (i32.const 13))
          (i32.const 12))
      (then unreachable))
    (local.set $min (i32.const 251))
    (local.set $max (i32.const -501))
    (loop $sample
      (local.set $value (i32.load16_s (local.get $at)))
      (if (i32.or (i32.lt_s (local.get $value) (i32.const -500))
                  (i32.gt_s (local.get $value) (i32.const 250)))
        (then unreachable))
      (local.set $warm (i32.add (local.get $warm)
        (i32.gt_s (local.get $value) (i32.const -180))))
      (local.set $min (select (local.get $value) (local.get $min)
        (i32.lt_s (local.get $value) (local.get $min))))
      (local.set $max (select (local.get $value) (local.get $max)
        (i32.gt_s (local.get $value) (local.get $max))))
      (local.set $sum (i32.add (local.get $sum) (local.get $value)))
      (local.set $at (i32.add (local.get $at) (i32.const 2)))
      (br_if $sample (i32.lt_u (local.get $at) (i32.const 12))))
    (i32.store8 (i32.const 47) (i32.add (i32.const 48) (local.get $warm)))
    (call $decimal (i32.const 53) (i32.const 57) (local.get $min))
    (call $decimal (i32.const 62) (i32.const 66) (local.get $max))
    (call $decimal (i32.const 71) (i32.const 76) (local.get $sum))
    (if (i32.ne (call $log (i32.const 32) (i32.const 45)) (i32.const 45))
      (then unreachable))))
