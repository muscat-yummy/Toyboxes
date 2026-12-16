;; Observe bounded linear-memory growth without writing guest data.
;; run(delta, reserved): delta 0, 1 or 2; the second argument is unused.
;; Delta zero observes current pages. A refused request returns -1 and
;; must leave the current number of pages unchanged.
(module
  (memory 1 3)
  (func (export "run") (param i32 i32) (result i32)
    (local i32 i32) ;; pages before the request, result
    local.get 0
    i32.const 2
    i32.gt_u
    if (result i32)
      i32.const -1
    else
      memory.size
      local.set 2
      local.get 0
      memory.grow
      local.tee 3
      i32.const -1
      i32.eq
      if
        memory.size
        local.get 2
        i32.ne
        if
          unreachable
        end
      end
      local.get 3
    end))
