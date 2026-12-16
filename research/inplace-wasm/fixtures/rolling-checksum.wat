;; Mix a seed with each consecutive record index. The bound is fixed in
;; the fixture; negative counts are also rejected by the unsigned test.
;; run(seed, count), count in [0, 200000].
(module
  (func (export "run") (param i32 i32) (result i32)
    (local i32 i32) ;; index, state
    local.get 1
    i32.const 200000
    i32.gt_u
    if
      unreachable
    end
    local.get 0
    local.set 3

    block
      loop
        local.get 2
        local.get 1
        i32.ge_u
        br_if 1

        local.get 3
        local.get 2
        i32.const 0x9e3779b9
        i32.add
        i32.xor
        i32.const 5
        i32.rotl
        i32.const 0x85ebca6b
        i32.mul
        i32.const 0xc2b2ae35
        i32.add
        local.set 3

        local.get 2
        i32.const 1
        i32.add
        local.set 2
        br 0
      end
    end
    local.get 3))
