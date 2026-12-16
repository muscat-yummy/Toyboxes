"""Fixed source edit for the hash-verified PocketPy v2.2.1 tree."""
def patch(root):
    def replace(path, old, new, count=1):
        file = root / path
        code = file.read_bytes()
        if code.count(old) != count:
            raise ValueError(f"Unexpected pinned source at {path}")
        file.write_bytes(code.replace(old, new))

    signature = b"void c11_sbuf__write_quoted(c11_sbuf* self, c11_sv sv, char quote)"
    impl = b"static void write_quoted(c11_sbuf* self, c11_sv sv, char quote, bool is_json)"
    json_signature = b"void c11_sbuf__write_json_quoted(c11_sbuf* self, c11_sv sv)"
    stream = "src/common/sstream.c"
    replace(stream, signature + b" {", impl + b" {")
    replace(stream, b"        char c = sv.data[i];\n        switch(c) {",
            b"        char c = sv.data[i];\n"
            b"        if(is_json && c == '\\f') {\n"
            b"            c11_sbuf__write_cstrn(self, \"\\\\f\", 2);\n"
            b"            continue;\n"
            b"        }\n"
            b"        switch(c) {")
    marker = b"void c11_sbuf__write_hex("
    replace(stream, marker,
            signature + b" {\n    write_quoted(self, sv, quote, false);\n}\n"
            + json_signature + b" {\n    write_quoted(self, sv, '\"', true);\n}\n" + marker)
    replace("include/pocketpy/common/sstream.h", signature.replace(b"c11_sv sv,", b"c11_sv,") + b";",
            signature.replace(b"c11_sv sv,", b"c11_sv,") + b";\n" + json_signature + b";")

    for buf, source in ((b"ctx->buf", b"py_tosv(k)"),
                        (b"ctx->buf", b"py_name2sv(k)"),
                        (b"buf", b"py_tosv(obj)")):
        args = buf + b", " + source
        replace("src/modules/json.c",
                b"c11_sbuf__write_quoted(" + args + b", '\"');",
                b"c11_sbuf__write_json_quoted(" + args + b");")
