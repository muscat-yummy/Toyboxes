// wasi-libc's own stdio/termination paths must never consume host capabilities.
#include <wasi/api.h>
#define DENY(name, ...) \
    __wasi_errno_t __wrap___wasi_##name(__VA_ARGS__) {return __WASI_ERRNO_BADF;}
DENY(fd_close, __wasi_fd_t fd)
DENY(fd_fdstat_get, __wasi_fd_t fd, __wasi_fdstat_t *s)
DENY(fd_prestat_get, __wasi_fd_t fd, __wasi_prestat_t *s)
DENY(fd_prestat_dir_name, __wasi_fd_t fd, uint8_t *p, __wasi_size_t n)
DENY(fd_read, __wasi_fd_t fd, const __wasi_iovec_t *v, size_t n, __wasi_size_t *size)
DENY(fd_write, __wasi_fd_t fd, const __wasi_ciovec_t *v, size_t n, __wasi_size_t *size)
DENY(fd_seek, __wasi_fd_t fd, __wasi_filedelta_t off, __wasi_whence_t w, __wasi_filesize_t *o)
DENY(poll_oneoff, const __wasi_subscription_t *s, __wasi_event_t *ev, __wasi_size_t n, __wasi_size_t *size)
_Noreturn void __wrap___wasi_proc_exit(__wasi_exitcode_t code) { __builtin_trap(); }

// Abort this guest rather than continuing if the configured memory ceiling
// prevents the interpreter from allocating its own data structures.
#include <stdlib.h>
void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);

void *__wrap_malloc(size_t size) {
    void *p = __real_malloc(size);
    if (size && !p) __builtin_trap();
    return p;
}

void *__wrap_calloc(size_t count, size_t size) {
    void *p = __real_calloc(count, size);
    if (size && count && !p) __builtin_trap();
    return p;
}

void *__wrap_realloc(void *ptr, size_t size) {
    void *p = __real_realloc(ptr, size);
    if (size && !p) __builtin_trap();
    return p;
}
