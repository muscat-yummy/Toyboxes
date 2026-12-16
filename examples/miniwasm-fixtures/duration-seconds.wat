;; Convert a signed duration to seconds: unit 0=minutes, 1=hours, 2=days.
(module
  (func (export "run") (param i64 i32) (result i64)
    block
      block
        block
          block
            local.get 1
            br_table 0 1 2 3
          end
          local.get 0
          i64.const 60
          i64.mul
          return
        end
        local.get 0
        i64.const 3600
        i64.mul
        return
      end
      local.get 0
      i64.const 86400
      i64.mul
      return
    end
    unreachable))
