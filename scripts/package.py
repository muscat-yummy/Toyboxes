#!/usr/bin/env python3
"""Build a deterministic ToyBoxes ZIP from a trusted native Cargo build."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import sys
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MAX_FILE = 64 * 1024 * 1024
EPOCH = (1980, 1, 1, 0, 0, 0)

TARGETS = {
    "x86_64-unknown-linux-gnu": ("linux", "toyboxes"),
    "aarch64-apple-darwin": ("macos", "toyboxes"),
    "x86_64-pc-windows-msvc": ("windows", "toyboxes.exe"),
}
VERSION = re.compile(r"\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?", re.ASCII)
COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*", re.ASCII)
DEVICES = re.compile(r"(?:aux|con|nul|prn|com[1-9]|lpt[1-9])(?:\.|$)", re.I)
CORE = (
    "README.md", "LICENSE", "THIRD_PARTY.md", "THIRD_PARTY_NOTICES.txt",
    "SECURITY.md", "ROADMAP.md", "AGENTS.md", "llms.txt", "llms-full.txt",
    "schema/toybox.schema.json",
)
SAMPLES = (
    "examples/hello.toybox", "examples/hello.wasm", "examples/hello.wat",
    "examples/receipt.toybox", "examples/receipt.wasm", "examples/receipt.wat",
    "examples/hosting/counter.wasm", "examples/hosting/counter.wat",
    "examples/hosting/east.toybox", "examples/hosting/west.toybox",
    "examples/python/main.py", "examples/python/report.toybox",
    "examples/python/csv_report.py", "examples/python/csv-report.toybox",
    "examples/assemble.rs", "examples/connected.rs", "examples/embed.rs",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_file(path):
    metadata = path.lstat()
    require(stat.S_ISREG(metadata.st_mode), f"not a regular file: {path}")
    require(0 < metadata.st_size <= MAX_FILE, f"invalid file size: {path}")
    with path.open("rb") as reader:
        data = reader.read(MAX_FILE + 1)
    require(len(data) == metadata.st_size, f"file changed during read: {path}")
    return data


def package_version():
    config = tomllib.loads(read_file(ROOT / "Cargo.toml").decode("utf-8"))
    info = config["package"]
    version = info["version"]
    require(info["name"] == "toyboxes", "expected ToyBoxes Cargo package")
    require(VERSION.fullmatch(version), "invalid package version")
    return version


def linux_metadata(data):
    require(data.startswith(b"\x7fELF\x02\x01\x01"), "expected little-endian ELF64")
    require(data[7] in (0, 3), "unexpected ELF OS ABI")
    kind, machine, version, entry, offset, _, _, size, stride, count, _, _, _ = (
        struct.unpack_from("<HHIQQQIHHHHHH", data, 16)
    )
    require(kind in (2, 3) and machine == 62 and version == 1 and entry != 0,
            "expected a Linux x86-64 executable")
    require(size == 64 and stride == 56 and 0 < count <= 128
            and size <= offset and offset + stride * count <= len(data),
            "malformed ELF program header table")
    interpreters = []
    for index in range(count):
        kind, _, start, _, _, length, _, _ = struct.unpack_from(
            "<IIQQQQQQ", data, offset + index * stride
        )
        if kind == 3:  # PT_INTERP
            require(0 < length <= 256 and start + length <= len(data),
                    "malformed ELF interpreter record")
            interpreters.append(data[start:start + length])
    loader = "/lib64/ld-linux-x86-64.so.2"
    require(interpreters == [loader.encode("ascii") + b"\0"],
            "expected GNU glibc loader, not musl or a static executable")
    return {"format": "ELF64", "loader": loader, "libc": "glibc"}


def windows_metadata(data):
    require(data.startswith(b"MZ"), "expected a PE executable")
    start, = struct.unpack_from("<I", data, 60)
    require(start >= 64 and data[start:start + 4] == b"PE\0\0", "malformed PE signature")
    machine, sections, _, _, _, size, flags = struct.unpack_from("<HHIIIHH", data, start + 4)
    # IMAGE_FILE_EXECUTABLE_IMAGE is set; IMAGE_FILE_DLL is not.
    require(machine == 0x8664 and (flags & 0x2002) == 2 and 1 <= sections <= 96,
            "expected a Windows x64 executable, not a DLL")
    optional = start + 24
    require(size >= 112 and optional + size + sections * 40 <= len(data),
            "malformed PE headers")
    magic, = struct.unpack_from("<H", data, optional)
    subsystem, = struct.unpack_from("<H", data, optional + 68)
    require(magic == 0x20B and subsystem == 3, "expected a PE32+ console executable")
    return {"format": "PE32+", "subsystem": "console"}


def macos_metadata(data):
    magic, cpu, _, kind, count, size, _, _ = struct.unpack_from("<8I", data)
    require(magic == 0xFEEDFACF and cpu == 0x0100000C and kind == 2,
            "expected a thin macOS arm64 Mach-O executable")
    end = 32 + size
    require(0 < count <= 1024 and end <= len(data), "malformed Mach-O load command table")
    start = 32
    versions = []
    for _ in range(count):
        require(start + 8 <= end, "missing Mach-O load command")
        command, length = struct.unpack_from("<II", data, start)
        require(length >= 8 and length % 8 == 0 and start + length <= end,
                "malformed Mach-O load command")
        if command == 0x32:  # LC_BUILD_VERSION
            require(length >= 24, "truncated Mach-O build version")
            platform, minimum = struct.unpack_from("<II", data, start + 8)
            require(platform == 1, "expected macOS rather than another Apple platform")
            versions.append(minimum)
        elif command == 0x24:  # LC_VERSION_MIN_MACOSX
            require(length >= 16, "truncated Mach-O minimum version")
            minimum, = struct.unpack_from("<I", data, start + 8)
            versions.append(minimum)
        start += length
    require(start == end and len(versions) == 1 and versions[0] > 0,
            "missing or inconsistent macOS deployment version")
    minimum = versions[0]
    return {"format": "Mach-O", "macos_min_version": f"{minimum >> 16}.{minimum >> 8 & 255}.{minimum & 255}"}


def image_metadata(data, os_name):
    parsers = {"linux": linux_metadata, "windows": windows_metadata, "macos": macos_metadata}
    try:
        return parsers[os_name](data)
    except (IndexError, struct.error) as exc:
        raise ValueError("truncated executable header") from exc


def safe_archive_name(name):
    require(
        all(COMPONENT.fullmatch(part) and not part.endswith(".") and not DEVICES.match(part)
            for part in name.split("/")),
        f"unsafe archive path: {name!r}",
    )
    return name


def names_in(directory, pattern):
    path = ROOT / directory
    require(path.is_dir() and not path.is_symlink(), f"missing directory: {directory}")
    files = sorted(file.relative_to(ROOT).as_posix() for file in path.glob(pattern))
    require(bool(files), f"no packaged files in {directory}")
    return files


def toolchain_notices(copyright_path):
    require(copyright_path.name == "COPYRIGHT-library.html",
            "use the build rustc sysroot's COPYRIGHT-library.html")
    copyright_html = read_file(copyright_path)
    require(b"Copyright notices for The Rust Standard Library" in copyright_html[:4096],
            "expected the Rust standard library's copyright inventory")
    directory = copyright_path.parent / "licenses"
    require(directory.is_dir() and not directory.is_symlink(),
            "missing or invalid Rust toolchain licenses directory")
    result = {"toolchain/Rust-COPYRIGHT-library.html": (copyright_html, 0o644)}
    for name in ("MIT.txt", "Apache-2.0.txt", "LLVM-exception.txt"):
        result[f"toolchain/licenses/{name}"] = (read_file(directory / name), 0o644)
    return result


def package_files():
    names = [*CORE, *SAMPLES, *names_in("docs", "*.md"), *names_in("THIRD_PARTY", "*.txt")]
    require("docs/install.md" in names, "missing portable install guide")
    # Always include all recorded interpreter notices, even for the slim
    # build. Use the source digest inventory to detect missing notices.
    python = ROOT / "runtimes/python"
    inventory = read_file(python / "SHA256SUMS").decode("ascii")
    notices = 0
    result = {name: (read_file(ROOT / name), 0o644) for name in names}
    for line in inventory.splitlines():
        digest, name = line.split(maxsplit=1)
        if not name.startswith("licenses/"):
            continue
        safe_archive_name(name)
        data = read_file(python / name)
        require(hashlib.sha256(data).hexdigest() == digest, f"runtime notice digest mismatch: {name}")
        archive_name = f"runtimes/python/{name}"
        require(archive_name not in result, "duplicate interpreter notice")
        result[archive_name] = (data, 0o644)
        notices += 1
    require(notices > 0, "missing interpreter notices")
    return result


def build(zip_path, hash_path, root_name, files):
    seen = set()
    for name in files:
        full = safe_archive_name(f"{root_name}/{name}")
        require(full.casefold() not in seen, f"case-insensitive archive collision: {name}")
        seen.add(full.casefold())
    made_zip = made_hash = False
    try:
        with zip_path.open("xb") as output:
            made_zip = True
            # Fixed metadata and stored data make output independent of zlib.
            # No directory entries are needed: all files have a common root.
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
                for name, (data, mode) in sorted(files.items()):
                    info = zipfile.ZipInfo(f"{root_name}/{name}", date_time=EPOCH)
                    info.create_system = 3  # Unix permissions understood by Info-ZIP
                    info.external_attr = (stat.S_IFREG | mode) << 16
                    archive.writestr(info, data)
        with zip_path.open("rb") as reader:
            digest = hashlib.file_digest(reader, "sha256").hexdigest()
        with hash_path.open("x", newline="\n", encoding="ascii") as sidecar:
            made_hash = True
            sidecar.write(f"{digest}  {zip_path.name}\n")
    except BaseException:
        if made_hash:
            hash_path.unlink(missing_ok=True)
        if made_zip:
            zip_path.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--target", required=True, choices=tuple(TARGETS))
    parser.add_argument("--rust-notices", required=True, type=Path,
                        help="COPYRIGHT-library.html from the build rustc sysroot")
    parser.add_argument("--variant", choices=("default", "slim"), default="default")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    os_name, filename = TARGETS[args.target]
    try:
        require(args.binary.name == filename, f"binary filename must be {filename}")
        version = package_version()
        data = read_file(args.binary)
        metadata = {
            "schema_version": 1,
            "package": "ToyBoxes",
            "version": version,
            "target": args.target,
            "variant": args.variant,
            "binary": f"bin/{filename}",
            "binary_sha256": hashlib.sha256(data).hexdigest(),
            "image": image_metadata(data, os_name),
        }
        files = {**package_files(), **toolchain_notices(args.rust_notices)}
        files[metadata["binary"]] = (data, 0o755)
        files["PACKAGE.json"] = (
            (json.dumps(metadata, indent=2, sort_keys=True) + "\n").encode("utf-8"), 0o644
        )
        suffix = "" if args.variant == "default" else "-slim"
        root_name = f"ToyBoxes-{version}-{args.target}{suffix}"
        args.output_dir.mkdir(parents=True, exist_ok=True)
        zip_path = args.output_dir / (root_name + ".zip")
        hash_path = args.output_dir / (zip_path.name + ".sha256")
        require(not zip_path.exists() and not hash_path.exists(),
                "output archive or checksum already exists; use an empty output location")
        build(zip_path, hash_path, root_name, files)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"package: {exc}\n")
    print(zip_path)
    print(hash_path)


if __name__ == "__main__":
    main()
