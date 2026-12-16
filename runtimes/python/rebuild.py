#!/usr/bin/env python3
"""Reproduce or compare the bundled ToyBoxes Python guest. No network access."""
import argparse
from hashlib import file_digest
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
POCKETPY = "077a6df5d9adc5bdcb1f1f59f9e5910ee2d1b16ab62816f58b1d152baaa20287"
SDK = "92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72"


def extract(path, expected, dest):
    with path.open("rb") as f:
        if file_digest(f, "sha256").hexdigest() != expected:
            raise SystemExit(f"Unexpected SHA-256: {path}")
        f.seek(0)
        with tarfile.open(fileobj=f, mode="r:gz") as src:
            src.extractall(dest, filter="data")


def restrict_modules(root):
    # Exclude system APIs, raw C memory access, unsafe deserialization,
    # instrumentation, and game-specific extension modules. The import
    # allowlist in the host, not this trimming, is the security boundary.
    file = root / "src/interpreter/vm.c"
    code = file.read_text()
    for name in ("time", "random", "pickle", "pkpy", "os", "io", "stdc",
                 "array2d", "vmath", "easing", "dis", "inspect"):
        call = f"    pk__add_module_{name}();\n"
        if code.count(call) != 1:
            raise SystemExit(f"Unexpected upstream module registration: {name}")
        code = code.replace(call, "")
    file.write_text(code)
    # Without the vmath registrations, these ids might be allocated to
    # unrelated user-defined classes. Omit the specialized vector unpacker.
    file = root / "src/interpreter/ceval.c"
    code = file.read_text()
    start = code.index("                case tp_vec2i: {")
    end = code.index("                default: {", start)
    file.write_text(code[:start] + code[end:])


def embed_csv(root):
    # Append first-party source to the existing lazy in-memory module loader.
    # Use fixed-width octal escapes for non-ASCII and C-special bytes.
    original = (HERE / "csv.py").read_bytes()
    lines = [
        '"' + "".join(chr(c) if 32 <= c < 127 and c not in (34, 92)
                      else f"\\{c:03o}" for c in line) + '"'
        for line in original.splitlines(keepends=True)
    ]
    file = root / "src/common/_generated.c"
    code = file.read_text()
    dispatch = "const char* load_kPythonLib(const char* name) {\n"
    if code.count(dispatch) != 1:
        raise SystemExit("Unexpected PocketPy source-module dispatcher")
    addition = (
        "static const char toyboxes_csv[] =\n"
        + "\n".join(lines)
        + ";\n\n"
        + dispatch
        + '    if (strcmp(name, "csv") == 0) return toyboxes_csv;\n'
    )
    file.write_text(code.replace(dispatch, addition))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pocketpy", type=Path, help="PocketPy 2.2.1 source .tar.gz")
    p.add_argument("sdk", type=Path, help="WASI SDK 35.0 x86_64 Linux .tar.gz")
    p.add_argument("--out", type=Path, help="write an updated build instead of comparing")
    args = p.parse_args()
    with TemporaryDirectory() as temp:
        work = Path(temp)
        extract(args.pocketpy, POCKETPY, work)
        extract(args.sdk, SDK, work)
        root = work / "pocketpy-2.2.1"
        compiler = work / "wasi-sdk-35.0-x86_64-linux/bin/clang"
        restrict_modules(root)
        embed_csv(root)
        # The release tarball includes the generated Python library strings.
        # Never execute upstream build scripts or import host Python modules.
        files = sorted(str(f.relative_to(root)) for f in (root / "src").rglob("*.c")
                       if f.name not in ("time.c", "random.c", "pickle.c", "pkpy.c"))
        wrappers = ("__wasi_fd_close", "__wasi_fd_fdstat_get", "__wasi_fd_prestat_get",
                    "__wasi_fd_prestat_dir_name", "__wasi_fd_read", "__wasi_fd_write",
                    "__wasi_fd_seek", "__wasi_poll_oneoff", "__wasi_proc_exit",
                    "malloc", "calloc", "realloc")
        build = work / "guest.wasm"
        subprocess.run([
            compiler, "-std=gnu11", "-Os", "-fno-ident", "-DNDEBUG",
            "-DPK_ENABLE_OS=0", "-DPK_ENABLE_THREADS=0", "-DPK_ENABLE_DLL=0",
            "-ffunction-sections", "-fdata-sections", "-Iinclude",
            "-fno-fast-math", "-ffp-contract=off", "-nostartfiles",
            *files, HERE / "guest.c", HERE / "deny.c",
            *(f"-Wl,--wrap={sym}" for sym in wrappers),
            "-Wl,--no-entry,--export-memory,--strip-all,-z,stack-size=262144",
            "-o", build
        ], cwd=root, check=True, env={"LC_ALL": "C", "SOURCE_DATE_EPOCH": "0"})
        if args.out:
            args.out.write_bytes(build.read_bytes())
        elif build.read_bytes() != (HERE / "pocketpy.wasm").read_bytes():
            raise SystemExit("Guest differs from the checked-in file")
        else:
            print("Guest matches pocketpy.wasm byte for byte.")


if __name__ == "__main__":
    main()
