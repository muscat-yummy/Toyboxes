;; SPDX-License-Identifier: MIT
;; Generate this template with station-report.py before assembling.
;; One scan of the fixed sensor snapshot, with no ambient capabilities.
(module
  (import "toyboxes" "log" (func $log (param i32 i32) (result i32)))
  (memory (export "memory") 1 1)
  (data (i32.const 0)
    ;; @STATION_READINGS@
  )
  (data (i32.const 32768)
    ;; @STATION_LABELS@
  )

  (func $append_literal (param $out i32) (param $src i32) (param $size i32) (result i32)
    local.get $out
    local.get $src
    local.get $size
    memory.copy
    local.get $out
    local.get $size
    i32.add)

  (func $append_decimal (param $out i32) (param $value i64) (result i32)
    (local $magnitude i64) (local $place i64)
    local.get $value
    i64.const 0
    i64.lt_s
    if
      local.get $out
      i32.const 45
      i32.store8
      local.get $out
      i32.const 1
      i32.add
      local.set $out
      i64.const 0
      local.get $value
      i64.sub
      local.set $magnitude
    else
      local.get $value
      local.set $magnitude
    end

    i64.const 1
    local.set $place
    block $place_ready
      loop $place_loop
        local.get $magnitude
        local.get $place
        i64.div_u
        i64.const 10
        i64.lt_u
        br_if $place_ready
        local.get $place
        i64.const 10
        i64.mul
        local.set $place
        br $place_loop
      end
    end

    loop $digit
      local.get $out
      local.get $magnitude
      local.get $place
      i64.div_u
      i32.wrap_i64
      i32.const 48
      i32.add
      i32.store8
      local.get $out
      i32.const 1
      i32.add
      local.set $out
      local.get $magnitude
      local.get $place
      i64.rem_u
      local.set $magnitude
      local.get $place
      i64.const 10
      i64.div_u
      local.tee $place
      i64.const 0
      i64.ne
      br_if $digit
    end
    local.get $out)

  (func (export "_start")
    (local $offset i32) (local $value i32) (local $count i32)
    (local $sum i32) (local $minimum i32) (local $maximum i32)
    (local $b0 i32) (local $b1 i32) (local $b2 i32) (local $b3 i32)
    (local $weighted i64) (local $out i32) (local $length i32)

    i32.const 32767
    local.set $minimum
    i32.const -32768
    local.set $maximum
    block $done
      loop $reading
        local.get $offset
        i32.const @READING_BYTES@
        i32.ge_u
        br_if $done

        local.get $offset
        i32.load16_s
        local.set $value
        local.get $count
        i32.const 1
        i32.add
        local.set $count

        local.get $sum
        local.get $value
        i32.add
        local.set $sum
        local.get $weighted
        local.get $count
        i64.extend_i32_u
        local.get $value
        i64.extend_i32_s
        i64.mul
        i64.add
        local.set $weighted
        local.get $value
        local.get $minimum
        i32.lt_s
        if
          local.get $value
          local.set $minimum
        end
        local.get $value
        local.get $maximum
        i32.gt_s
        if
          local.get $value
          local.set $maximum
        end

        ;; Bin edges are 0, 50 and 100 tenths of one degree Celsius.
        local.get $value
        i32.const 0
        i32.lt_s
        if
          local.get $b0
          i32.const 1
          i32.add
          local.set $b0
        else
          local.get $value
          i32.const 50
          i32.lt_s
          if
            local.get $b1
            i32.const 1
            i32.add
            local.set $b1
          else
            local.get $value
            i32.const 100
            i32.lt_s
            if
              local.get $b2
              i32.const 1
              i32.add
              local.set $b2
            else
              local.get $b3
              i32.const 1
              i32.add
              local.set $b3
            end
          end
        end

        local.get $offset
        i32.const 2
        i32.add
        local.set $offset
        br $reading
      end
    end

    ;; The generated ASCII fields use at most 256 bytes from this address.
    i32.const 49152
    local.set $out
    ;; @STATION_EMIT@
    local.get $out
    i32.const 49152
    i32.sub
    local.tee $length
    i32.const 256
    i32.gt_u
    if
      unreachable
    end
    i32.const 49152
    local.get $length
    call $log
    local.get $length
    i32.ne
    if
      unreachable
    end))
