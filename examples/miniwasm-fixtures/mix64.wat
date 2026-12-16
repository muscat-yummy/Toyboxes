;; Mix two bit patterns, with a caller-selected shift. A deterministic
;; numeric workload, not a cryptographic hash or random-number generator.
;;
;; Reference (u64(x) = x mod 2^64):
;;     v = u64((u64(a) XOR u64(b << (shift mod 64))) + 0x9e3779b97f4a7c15)
;;     v = u64((v XOR (v >> 29)) * 0xd6e8feb86659fd93)
;;     return v XOR (v >> 32)
;; Both right shifts are unsigned. Signed-decimal expected results:
;; run(0, 0, 0) = -2852932971733200663 (0xd8685893e3d7d0e9)
;; run(7, 11, 17) = 1454827386009226425 (0x143095ccb0970cb9)
;; run(-9223372036854775808, 1, 65) = 1238037819975657858 (0x112e64d67e25e982)
;; run(-1, -1, -1) = -7644472243213244686 (0x95e960ff37f0e6f2)
;; locals: 0 first word, 1 second word, 2 shift, 3 temporary
(module
  (func (export "run") (param i64) (param i64) (param i64) (result i64)
    (local i64)
    local.get 0
    local.get 1
    local.get 2
    i64.shl
    i64.xor
    i64.const 0x9e3779b97f4a7c15
    i64.add
    local.set 3
    local.get 3
    local.get 3
    i64.const 29
    i64.shr_u
    i64.xor
    i64.const 0xd6e8feb86659fd93
    i64.mul
    local.set 3
    local.get 3
    local.get 3
    i64.const 32
    i64.shr_u
    i64.xor))
