;; Fixed-point heat diffusion on a 128x128 grid, 32 full Jacobi sweeps.
(module
  (import "toyboxes" "env" (func $env (param i32 i32 i32 i32) (result i32)))
  (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
  (memory (export "memory") 3 3)
  (data (i32.const 131072) "SEED")
  (data (i32.const 131088) "0123456789abcdef")
  (data (i32.const 131104) "sum=0000000000000000 weighted=0000000000000000\0a")

  (func $hex (param $end i32) (param $n i64) (local $left i32)
    (local.set $left (i32.const 16))
    (loop $digit
      (local.set $end (i32.sub (local.get $end) (i32.const 1)))
      (i32.store8 (local.get $end)
        (i32.load8_u offset=131088 (i32.and (i32.wrap_i64 (local.get $n)) (i32.const 15))))
      (local.set $n (i64.shr_u (local.get $n) (i64.const 4)))
      (local.set $left (i32.sub (local.get $left) (i32.const 1)))
      (br_if $digit (local.get $left))))

  (func (export "_start")
    (local $seed i32) (local $a i32) (local $b i32) (local $t i32)
    (local $i i32) (local $r i32) (local $c i32) (local $p i32)
    (local $src i32) (local $dst i32) (local $sweep i32)
    (local $value i64) (local $sum i64) (local $weighted i64)

    (if (i32.ne
          (call $env (i32.const 131072) (i32.const 4) (i32.const 131080) (i32.const 2))
          (i32.const 2)) (then unreachable))
    (local.set $a (i32.sub (i32.load8_u (i32.const 131080)) (i32.const 48)))
    (local.set $b (i32.sub (i32.load8_u (i32.const 131081)) (i32.const 48)))
    (if (i32.or (i32.gt_u (local.get $a) (i32.const 9))
                (i32.gt_u (local.get $b) (i32.const 9))) (then unreachable))
    (local.set $seed (i32.add (i32.mul (local.get $a) (i32.const 10)) (local.get $b)))

    (loop $init
      (local.set $r (i32.shr_u (local.get $i) (i32.const 7)))
      (local.set $c (i32.and (local.get $i) (i32.const 127)))
      (local.set $p (i32.shl (local.get $i) (i32.const 2)))
      (local.set $t (local.get $seed))
      (if (i32.or
            (i32.or (i32.eqz (local.get $r)) (i32.eq (local.get $r) (i32.const 127)))
            (i32.or (i32.eqz (local.get $c)) (i32.eq (local.get $c) (i32.const 127))))
        (then
          (local.set $t
            (i32.add (i32.const 512)
              (i32.rem_u
                (i32.add
                  (i32.add (i32.mul (local.get $seed) (i32.const 17))
                           (i32.mul (i32.mul (local.get $r) (local.get $r)) (i32.const 3)))
                  (i32.add (i32.mul (i32.mul (local.get $c) (local.get $c)) (i32.const 5))
                           (i32.mul (i32.mul (local.get $r) (local.get $c)) (i32.const 7))))
                (i32.const 997))))))
      (i32.store (local.get $p) (local.get $t))
      (i32.store offset=65536 (local.get $p) (local.get $t))
      (local.set $i (i32.add (local.get $i) (i32.const 1)))
      (br_if $init (i32.lt_u (local.get $i) (i32.const 16384))))

    (local.set $dst (i32.const 65536))
    (loop $sweeps
      (local.set $r (i32.const 1))
      (loop $rows
        (local.set $c (i32.const 1))
        (local.set $p (i32.add (i32.shl (local.get $r) (i32.const 9)) (i32.const 4)))
        (loop $columns
          (local.set $a (i32.add (local.get $src) (local.get $p)))
          (i32.store (i32.add (local.get $dst) (local.get $p))
            (i32.shr_u
              (i32.add
                (i32.add (i32.load (i32.sub (local.get $a) (i32.const 4)))
                         (i32.load offset=4 (local.get $a)))
                (i32.add (i32.load (i32.sub (local.get $a) (i32.const 512)))
                         (i32.load offset=512 (local.get $a))))
              (i32.const 2)))
          (local.set $p (i32.add (local.get $p) (i32.const 4)))
          (local.set $c (i32.add (local.get $c) (i32.const 1)))
          (br_if $columns (i32.lt_u (local.get $c) (i32.const 127))))
        (local.set $r (i32.add (local.get $r) (i32.const 1)))
        (br_if $rows (i32.lt_u (local.get $r) (i32.const 127))))
      (local.set $t (local.get $dst))
      (local.set $dst (local.get $src))
      (local.set $src (local.get $t))
      (local.set $sweep (i32.add (local.get $sweep) (i32.const 1)))
      (br_if $sweeps (i32.lt_u (local.get $sweep) (i32.const 32))))

    (local.set $i (i32.const 0))
    (loop $reduce
      (local.set $value (i64.extend_i32_u
        (i32.load (i32.add (local.get $src) (i32.shl (local.get $i) (i32.const 2))))))
      (local.set $i (i32.add (local.get $i) (i32.const 1)))
      (local.set $sum (i64.add (local.get $sum) (local.get $value)))
      (local.set $weighted (i64.add (local.get $weighted)
        (i64.mul (i64.extend_i32_u (local.get $i)) (local.get $value))))
      (br_if $reduce (i32.lt_u (local.get $i) (i32.const 16384))))
    (call $hex (i32.const 131124) (local.get $sum))
    (call $hex (i32.const 131150) (local.get $weighted))
    (if (i32.ne (call $log (i32.const 131104) (i32.const 47)) (i32.const 47))
      (then unreachable))))
