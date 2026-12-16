// ToyBoxes' entire Python adapter executes inside Wasm, including parsing.
// Neither a Python object nor a guest pointer is trusted by the host.
#include "pocketpy.h"
#include <stdlib.h>
#include <string.h>

#define IMPORT(name) __attribute__((import_module("toyboxes"), import_name(name)))
IMPORT("source") extern int source(char *dst, int cap);
IMPORT("log") extern int log_bytes(const char *text, int len);
IMPORT("env") extern int get_value(const char *key, int len, void *dst, int cap);
IMPORT("read") extern int read_bytes(const char *path, int len, void *dst, int cap);
IMPORT("write") extern int write_bytes(const char *path, int len, const void *src, int size);

static bool fetch(int argc, py_Ref argv, bool file) {
    PY_CHECK_ARGC(1);
    PY_CHECK_ARG_TYPE(0, tp_str);
    c11_sv key = py_tosv(argv);
    int (*query)(const char *, int, void *, int) = file ? read_bytes : get_value;
    int n = query(key.data, key.size, NULL, 0);
    if (n == -2) {
        py_newnone(py_retval());
        return true;
    }
    if (n < 0 || n > 65536) return RuntimeError("ToyBoxes lookup failed (%d)", n);
    void *data = file ? (void *)py_newbytes(py_retval(), n)
                      : (void *)py_newstrn(py_retval(), n);
    if (n && query(key.data, key.size, data, n) != n)
        return RuntimeError("ToyBoxes lookup changed");
    return true;
}

static bool env(int argc, py_Ref argv) { return fetch(argc, argv, false); }
static bool read_file(int argc, py_Ref argv) { return fetch(argc, argv, true); }

static bool write_file(int argc, py_Ref argv) {
    PY_CHECK_ARGC(2);
    PY_CHECK_ARG_TYPE(0, tp_str);
    PY_CHECK_ARG_TYPE(1, tp_bytes);
    c11_sv path = py_tosv(argv);
    int n;
    const unsigned char *data = py_tobytes(py_arg(1), &n);
    int result = write_bytes(path.data, path.size, data, n);
    if (result < 0) return RuntimeError("ToyBoxes write failed (%d)", result);
    py_newint(py_retval(), result);
    return true;
}

static void output(const char *text) {
    size_t n = strlen(text);
    while (n) {
        int chunk = n > 65536 ? 65536 : (int)n;
        // Try not to split a UTF-8 character across host calls.
        if (n > 65536) {
            while (chunk > 65532 && (text[chunk] & 0xc0) == 0x80) chunk--;
        }
        if (log_bytes(text, chunk) != chunk) __builtin_trap();
        text += chunk;
        n -= chunk;
    }
}

static int no_input(void) { return -1; }
static void no_flush(void) {}
// Internal VM timestamps only. No time or entropy API is provided.
int64_t time_ns(void) { return 0; }

__attribute__((export_name("_start")))
void guest_main(void) {
    int n = source(NULL, 0);
    if (n < 0 || n > 1048576) __builtin_trap();
    char *src = malloc(n + 1);
    if (!src || source(src, n) != n || memchr(src, 0, n)) __builtin_trap();
    src[n] = 0;

    py_initialize();
    py_callbacks()->print = output;
    py_callbacks()->flush = no_flush;
    py_callbacks()->getchr = no_input;
    py_Ref mod = py_newmodule("toyboxes");
    py_bindfunc(mod, "env", env);
    py_bindfunc(mod, "read", read_file);
    py_bindfunc(mod, "write", write_file);
    if (!py_exec(src, "<script>", EXEC_MODE, NULL)) {
        output(py_formatexc());
        output("\n");
        __builtin_trap();
    }
    free(src);
    py_finalize();
}
