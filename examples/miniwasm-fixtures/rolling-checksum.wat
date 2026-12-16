;; A finite rolling checksum over descending 32-bit words, for exercising
;; branch, local, wraparound and fuel behavior. It is not a security hash.
;;
;; Reference: d = u32(seed) XOR 0x811c9dc5
;; For n = min(u32(count), 131072) down to 1:
;;     d = ((d XOR n) * 0x01000193) mod 2^32
;; Interpret final d as signed for a signed-decimal CLI.
;; run(12345, 0)      = -2128826884 (0x811cadfc)
;; run(12345, 7)      =  1998928772 (0x77253b84)
;; run(2026, 100000)  =  -610002929 (0xdba4180f)
;; run(-1, -1)       = -2074254790 (0x845d623a; bounded unsigned count)
;; locals: 0 seed, 1 remaining words, 2 digest
(module
  (func (export "run") (param i32) (param i32) (result i32)
    (local i32)
    local.get 1
    i32.const 131072
    i32.gt_u
    if
      i32.const 131072
      local.set 1
    end
    local.get 0
    i32.const 0x811c9dc5
    i32.xor
    local.set 2
    block
      loop
        local.get 1
        i32.eqz
        br_if 1 ;; exit the outer block
        local.get 2
        local.get 1
        i32.xor
        i32.const 0x01000193
        i32.mul
        local.set 2
        local.get 1
        i32.const 1
        i32.sub
        local.set 1
        br 0 ;; repeat the loop
      end
    end
    local.get 2))
