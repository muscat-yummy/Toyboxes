"""Validate and run a trusted local ToyBoxes build ZIP. Python 3.11+, stdlib only."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

MAX_ARCHIVE = 32 << 20
MAX_ENTRY = 16 << 20
MAX_EXPANDED = 64 << 20
MAX_ENTRIES = 256
HEX = r"[0-9a-f]{64}"
PART = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{n}" for prefix in ("COM", "LPT") for n in range(1, 10)
}
TARGETS = {
    "x86_64-unknown-linux-gnu": ("Linux", {"x86_64", "amd64"}, "bin/toyboxes"),
    "aarch64-apple-darwin": ("Darwin", {"arm64", "aarch64"}, "bin/toyboxes"),
    "x86_64-pc-windows-msvc": ("Windows", {"amd64", "x86_64"}, "bin/toyboxes.exe"),
}
REQUIRED = (
    "PACKAGE.json", "LICENSE", "THIRD_PARTY.md", "THIRD_PARTY_NOTICES.txt",
    "SECURITY.md", "README.md",
    "docs/install.md", "examples/hello.wasm", "examples/hello.toybox",
    "examples/receipt.wasm", "examples/receipt.toybox",
    "examples/python/main.py", "examples/python/report.toybox",
    "examples/python/csv_report.py", "examples/python/csv-report.toybox",
    "runtimes/python/licenses/PocketPy.txt", "toolchain/Rust-COPYRIGHT-library.html",
    "toolchain/licenses/MIT.txt", "toolchain/licenses/Apache-2.0.txt",
    "toolchain/licenses/LLVM-exception.txt",
)


def need(test, reason):
    if not test:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as fh:
        return file_digest(fh, "sha256").hexdigest()


def check_sidecar(path):
    need(path.suffix == ".zip" and path.is_file() and not path.is_symlink(),
         "expected a regular package ZIP")
    need(0 < path.stat().st_size <= MAX_ARCHIVE, "package ZIP exceeds the archive size bound")
    sidecar = path.with_suffix(".zip.sha256")
    need(sidecar.is_file() and not sidecar.is_symlink() and sidecar.stat().st_size <= 512,
         "missing or oversized SHA-256 sidecar")
    m = re.fullmatch(f"({HEX})  {re.escape(path.name)}\n?", sidecar.read_text(encoding="ascii"))
    need(m is not None, "SHA-256 sidecar must name exactly this ZIP")
    need(sha(path) == m[1], "package ZIP SHA-256 mismatch")
    return m[1]


def validate_members(archive, stem):
    members = archive.infolist()
    need(0 < len(members) <= MAX_ENTRIES, "unexpected number of ZIP entries")
    total = 0
    seen = {}
    for info in members:
        raw = info.orig_filename
        part = raw.removesuffix("/").split("/")
        needs_filesystem = info.is_dir() or len(part) > 1
        need(needs_filesystem and part[0] == stem, "ZIP entry is not beneath the expected root")
        need(all(PART.fullmatch(p) and not p.endswith(".")
                 and p.split(".", 1)[0].upper() not in RESERVED for p in part),
             "ZIP entry has a nonportable path")
        need(len(part) <= 9 and len(raw) <= 218, "ZIP entry path exceeds package bounds")
        name = "/".join(part).lower()
        need(name not in seen, "duplicate or case-conflicting ZIP entries")
        kind = stat.S_IFMT(info.external_attr >> 16)
        need(kind in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG),
             "ZIP entry is not a regular file or directory")
        need(not (info.flag_bits & 1) and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
             "unexpected ZIP encryption or compression")
        need(0 <= info.file_size <= (0 if info.is_dir() else MAX_ENTRY),
             "ZIP entry exceeds the expanded size bound")
        total += info.file_size
        need(total <= MAX_EXPANDED, "ZIP exceeds the total expanded size bound")
        seen[name] = info
    for name in seen:
        parts = name.split("/")
        for i in range(1, len(parts)):
            parent = seen.get("/".join(parts[:i]))
            need(parent is None or parent.is_dir(), "a file is also used as a directory")
    return members


def extract(package, dest):
    # This destination comes from TemporaryDirectory, not archive entries.
    # Never call extractall or restore owner/group/mode from the archive.
    with zipfile.ZipFile(package) as archive:
        for info in validate_members(archive, package.stem):
            target = dest.joinpath(*info.filename.removesuffix("/").split("/"))
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            remaining = info.file_size
            with archive.open(info) as src, target.open("xb") as out:
                while block := src.read(min(remaining + 1, 65536)):
                    remaining -= len(block)
                    need(remaining >= 0, "ZIP length changed during extraction")
                    out.write(block)
            need(remaining == 0, "ZIP member had an inaccurate uncompressed length")
            if os.name != "nt" and (info.external_attr >> 16) & 0o111:
                target.chmod(0o700)
    return dest / package.stem


def inspect_package(root, variant):
    metadata_path = root / "PACKAGE.json"
    need(metadata_path.is_file() and metadata_path.stat().st_size <= 16 << 10,
         "missing or oversized PACKAGE.json")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    need(isinstance(metadata, dict) and metadata.get("schema_version") == 1
         and metadata.get("package") == "ToyBoxes" and metadata.get("variant") == variant,
         "wrong package metadata or binary variant")
    target = metadata.get("target")
    need(isinstance(target, str) and target in TARGETS, "unsupported package target")
    version = metadata.get("version")
    need(isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-z0-9.+-]+)?", version),
         "invalid package version")
    suffix = "" if variant == "default" else "-slim"
    need(root.name == f"ToyBoxes-{version}-{target}{suffix}", "package name and metadata differ")
    binary_path = TARGETS[target][2]
    need(metadata.get("binary") == binary_path, "wrong binary path in metadata")
    exe = root / binary_path
    need(exe.is_file() and 0 < exe.stat().st_size <= MAX_ENTRY, "binary missing or invalid")
    need(sha(exe) == metadata.get("binary_sha256"), "packaged binary SHA-256 mismatch")
    need(all((root / p).is_file() and (root / p).stat().st_size > 0 for p in REQUIRED),
         "package missing notices, guide or sample")
    return metadata, exe


def linux_dependencies(path):
    data = path.read_bytes()
    need(len(data) >= 64 and data[:6] == b"\x7fELF\x02\x01", "expected a Linux ELF64 executable")
    machine = struct.unpack_from("<H", data, 18)[0]
    phoff = struct.unpack_from("<Q", data, 32)[0]
    entsize, count = struct.unpack_from("<HH", data, 54)
    need(machine == 62 and entsize == 56 and 0 < count <= 128 and phoff + entsize * count <= len(data),
         "invalid or mismatched Linux program headers")
    loads, interp, dynamic = [], [], []
    for i in range(count):
        kind, _, off, addr, _, size, _, _ = struct.unpack_from("<IIQQQQQQ", data, phoff + i * entsize)
        need(off + size <= len(data), "invalid ELF file range")
        if kind == 1:
            loads.append((off, addr, size))
        if kind == 2:
            dynamic.append((off, size))
        if kind == 3:
            interp.append(data[off:off + size])
    need(interp == [b"/lib64/ld-linux-x86-64.so.2\x00"] and len(dynamic) == 1,
         "expected the GNU x86-64 system loader")
    offset, size = dynamic[0]
    tags = {}
    for start in range(offset, offset + size, 16):
        need(start + 16 <= offset + size, "incomplete ELF dynamic entry")
        key, value = struct.unpack_from("<qQ", data, start)
        if key == 0:
            break
        tags.setdefault(key, []).append(value)
    need(15 not in tags and 29 not in tags, "package must not embed RPATH or RUNPATH")
    need(5 in tags and 10 in tags, "missing ELF dynamic string table")
    addr, size = tags[5][0], tags[10][0]
    for offset, base, length in loads:
        if base <= addr and addr - base + size <= length:
            strings = data[offset + addr - base:offset + addr - base + size]
            break
    else:
        raise ValueError("ELF string table is not file-backed")
    libraries = []
    for at in tags.get(1, []):
        end = strings.find(b"\x00", at)
        need(0 <= at < end, "invalid ELF dependency name")
        libraries.append(strings[at:end].decode("ascii"))
    need("libc.so.6" in libraries, "expected the GNU standard C library")
    need(set(libraries) <= {
        "ld-linux-x86-64.so.2", "libc.so.6", "libgcc_s.so.1", "libm.so.6",
        "libpthread.so.0", "librt.so.1", "libdl.so.2", "libutil.so.1",
    }, f"unexpected Linux dependency: {libraries!r}")
    return libraries


def smoke(root, metadata, exe, scratch, expects_python):
    system, arches, _ = TARGETS[metadata["target"]]
    need(system == platform.system() and platform.machine().lower() in arches,
         f"not on a native test host for {metadata['target']}")
    cwd = scratch / "operator data"
    empty_path = scratch / "empty PATH"
    home = scratch / "home"
    for directory in (cwd, empty_path, home):
        directory.mkdir()
    pool = cwd / "pool"
    env = {
        "TOYBOXES_HOME": str(pool),
        "PATH": str(empty_path),
        "HOME": str(home),
        "USERPROFILE": str(home),
        "TMP": str(cwd),
        "TEMP": str(cwd),
        "LC_ALL": "C",
    }
    if os.name == "nt":
        for key in ("SYSTEMROOT", "WINDIR"):
            if key in os.environ:
                env[key] = os.environ[key]
    else:
        need(exe.stat().st_mode & stat.S_IXUSR, "binary is missing executable ZIP metadata")

    def command(*args, error=None):
        result = subprocess.run(
            [str(exe), *map(str, args), "--json"], cwd=cwd, env=env,
            capture_output=True, timeout=20,
        )
        need(not result.stderr, f"unexpected stderr for {args[0]}: {result.stderr[:256]!r}")
        envelope = json.loads(result.stdout)
        need(isinstance(envelope, dict), "invalid JSON response")
        if error is None:
            need(result.returncode == 0 and envelope.get("ok") is True,
                 f"{args[0]} failed: {envelope!r}")
            return envelope.get("data")
        need(result.returncode != 0 and envelope.get("ok") is False
             and envelope.get("error", {}).get("code") == error,
             f"{args[0]} must fail with {error}: {envelope!r}")
        return None

    hello = "Hello, ToyBoxes!\n"
    examples = root / "examples"
    need(command("--version") == metadata["version"], "binary/ZIP version mismatch")
    need(command("run", examples / "hello.wasm")[0]["logs"] == hello, "unexpected Wasm output")
    if expects_python:
        python = command("run", examples / "python" / "main.py", "--memory", "32MiB")
        need(python[0]["logs"] == "Above 30 : [33, 37]\n", "unexpected standalone Python output")
        report = command("run", examples / "python" / "report.toybox")
        need(report[0]["logs"] == "Above 34 : [37]\n", "unexpected Python manifest output")
        csv_output = command("run", examples / "python" / "csv-report.toybox")
        need(csv_output[0]["logs"] == "West, shed: 27 C\n北口: 33 C\nGreenhouse: 29 C\n",
             "unexpected Python CSV output")
    else:
        command("run", examples / "python" / "main.py", "--memory", "32MiB", error="E_PYTHON_RUNTIME")
    need(not pool.exists(), "standalone run unexpectedly initialized a pool")

    command("init", "--memory", "128MiB", "--cpu", "0.5core")
    command("create", examples / "hello.toybox")
    command("create", examples / "receipt.toybox")
    rows = command("start", "hello", "receipt")
    need(len(rows) == 2 and all(r["error"] is None for r in rows), "batch did not finish")
    need(command("logs", "hello") == hello, "persisted log does not match")
    need(command("restart", "hello")[0]["logs"] == hello, "fresh execution on restart did not finish")
    usage = command("stats")
    need(usage["running"] == 0 and all(usage["used"][k] == 0 for k in ("cpu", "memory", "storage")),
         "finished package jobs still hold reservations")
    command("remove", "hello")
    command("remove", "receipt")
    need(command("list") == [], "pool did not become empty after remove")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--python-runtime", choices=("embedded", "none"), default="embedded")
    args = parser.parse_args()
    expects_python = args.python_runtime == "embedded"
    variant = "default" if expects_python else "slim"
    package = args.zip.absolute()
    try:
        digest = check_sidecar(package)
        with tempfile.TemporaryDirectory(prefix="toyboxes-portable-") as temp:
            scratch = Path(temp).resolve()
            root = extract(package, scratch)
            metadata, exe = inspect_package(root, variant)
            libs = linux_dependencies(exe) if metadata["target"].endswith("-linux-gnu") else None
            smoke(root, metadata, exe, scratch, expects_python)
        print(json.dumps({
            "package": package.name, "sha256": digest, "target": metadata["target"],
            "variant": variant, "linux_needed": libs, "native_smoke": "passed",
        }))
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, IndexError, TypeError,
            zipfile.BadZipFile, struct.error) as exc:
        sys.exit(f"Package verification failed: {exc}")


if __name__ == "__main__":
    main()
