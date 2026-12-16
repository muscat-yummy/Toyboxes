;; SPDX-License-Identifier: MIT
;; Generated fixture: emit one synthetic bilingual station export.
;; At most 58 KiB of useful UTF-8 TSV data; no file or ambient input.
(module
  (import "toyboxes" "log" (func (param i32 i32) (result i32)))
  (memory (export "memory") 1 1)
  (data (i32.const 0)
    ;; @STATION_REPORT@
  )
  (func (export "_start")
    i32.const 0
    i32.const @REPORT_BYTES@
    call 0
    i32.const @REPORT_BYTES@
    i32.ne
    if
      unreachable
    end))
