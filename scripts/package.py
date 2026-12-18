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
STATIC_TARGET = "x86_64-unknown-linux-musl"
STATIC_NOTICE_HASHES = {
    # Rust 1.100.1 src/llvm-project gitlink: 0a5579eb649d3634a9c30ac873300cc2944fa070
    "llvm-compiler-rt-LICENSE.txt": "1a8f1058753f1ba890de984e48f0242a3a5c29a6a8f2ed9fd813f36985387e8d",
    "llvm-libunwind-LICENSE.txt": "b5efebcaca80879234098e52d1725e6d9eb8fb96a19fce625d39184b705f7b6d",
    "musl-1.2.5-COPYRIGHT.txt": "f9bc4423732350eb0b3f7ed7e91d530298476f8fec0c6c427a1c04ade22655af",
    "rust-compiler-builtins-LICENSE.txt": "ab6eec6caf0fa5775e411c7a8bc6a45c4ef2956b0980b157ab74fc5cd62a928b",
}
# Official Rust 1.100.1 x86-64 Linux standard-library notice.
STATIC_RUST_NOTICE_SHA256 = "626556344c12679d7cab2c1aa2ce80de01937b62c2c88c62f0650a469be18799"

TARGETS = {
    "x86_64-unknown-linux-gnu": ("linux", "toyboxes"),
    STATIC_TARGET: ("linux-static", "toyboxes"),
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

# Explicit host-file samples need an embedded runtime and a supported backend.
FILE_INPUT_SAMPLE_TARGETS = frozenset((
    "x86_64-unknown-linux-gnu", "aarch64-apple-darwin", "x86_64-pc-windows-msvc",
))
FILE_INPUT_SAMPLES = {
    "examples/python/freezer-compare.py": "cdbdbc615918275aca184ba4c86741fb680c4414d414bbaa2f221a6db47e6065",
    "examples/python/freezer-compare.toybox": "3a7018f2312bf5201a3e2d361d8169e2c59afb11830447ce9ffbd04a72d35965",
    "examples/python/freezer-summary.py": "f8103b47d932851dbf6031eb4cd51fdfa45acf6d801fb5f147b4d371228ca6cf",
    "examples/python/freezer-summary.toybox": "1add4aefec6e8217e5bc7a00014e95295f5d41a3391374bacb9e18a7c68dff7b",
    "examples/python/freezer-a.bin": "5122a3ed620e7fd953abcd1b692be8694fffd90971d649c96411ceab32f79b4b",
    "examples/python/freezer-b.bin": "c6c2353a9d498092e9d482b07eb14d256c09249980731b7ba1d51feaaaa85a7f",
}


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


def check_static_dynamic(data, segments):
    # A static PIE can have PT_DYNAMIC for its own relocations. It must
    # not request a loader dependency or dynamic-library search path.
    require(len(segments) <= 1, "multiple ELF dynamic tables")
    for offset, length in segments:
        require(0 < length <= 65536 and length % 16 == 0 and offset + length <= len(data),
                "malformed ELF dynamic table")
        terminated = False
        for at in range(offset, offset + length, 16):
            tag, value = struct.unpack_from("<qQ", data, at)
            if tag == 0:  # DT_NULL
                require(value == 0, "malformed ELF dynamic terminator")
                terminated = True
                continue
            require(not terminated, "nonempty entry after ELF dynamic terminator")
            require(tag not in (1, 15, 29), "static image has DT_NEEDED, RPATH or RUNPATH")
        require(terminated, "missing ELF dynamic terminator")


def linux_metadata(data, *, static=False):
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
    interpreters, dynamic = [], []
    entry_in_load = False
    for index in range(count):
        kind, flags, start, vaddr, _, length, memory_length, _ = struct.unpack_from(
            "<IIQQQQQQ", data, offset + index * stride
        )
        if kind == 3:  # PT_INTERP
            require(0 < length <= 256 and start + length <= len(data),
                    "malformed ELF interpreter record")
            interpreters.append(data[start:start + length])
        if static and kind == 1:  # PT_LOAD; PF_X = 1
            require(start + length <= len(data) and length <= memory_length,
                    "malformed ELF load segment")
            entry_in_load |= bool(flags & 1 and vaddr <= entry < vaddr + length)
        if static and kind == 2:  # PT_DYNAMIC
            dynamic.append((start, length))
    if static:
        require(not interpreters, "static archive cannot contain an ELF interpreter")
        require(entry_in_load, "ELF entry is not in an executable load segment")
        check_static_dynamic(data, dynamic)
        # Musl is selected by the pinned build, not inferred from ELF tags.
        return {"format": "ELF64", "loader": None, "libc": "musl", "linkage": "static"}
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
        if os_name == "linux-static":
            return linux_metadata(data, static=True)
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


def toolchain_notices(copyright_path, *, static=False):
    require(copyright_path.name == "COPYRIGHT-library.html",
            "use the build rustc sysroot's COPYRIGHT-library.html")
    copyright_html = read_file(copyright_path)
    require(b"Copyright notices for The Rust Standard Library" in copyright_html[:4096],
            "expected the Rust standard library's copyright inventory")
    if static:
        require(hashlib.sha256(copyright_html).hexdigest() == STATIC_RUST_NOTICE_SHA256,
                "static archive needs the official Rust 1.100.1 x86-64 Linux notice")
    directory = copyright_path.parent / "licenses"
    require(directory.is_dir() and not directory.is_symlink(),
            "missing or invalid Rust toolchain licenses directory")
    result = {"toolchain/Rust-COPYRIGHT-library.html": (copyright_html, 0o644)}
    for name in ("MIT.txt", "Apache-2.0.txt", "LLVM-exception.txt"):
        result[f"toolchain/licenses/{name}"] = (read_file(directory / name), 0o644)
    return result


def package_files(target, variant):
    names = [*CORE, *SAMPLES, *names_in("docs", "*.md"), *names_in("THIRD_PARTY", "*.txt")]
    require("docs/install.md" in names, "missing portable install guide")
    # Always include all recorded interpreter notices, even for the slim
    # build. Use the source digest inventory to detect missing notices.
    python = ROOT / "runtimes/python"
    inventory = read_file(python / "SHA256SUMS").decode("ascii")
    notices = 0
    result = {name: (read_file(ROOT / name), 0o644) for name in names}
    if variant == "default" and target in FILE_INPUT_SAMPLE_TARGETS:
        for name, digest in FILE_INPUT_SAMPLES.items():
            data = read_file(ROOT / name)
            require(hashlib.sha256(data).hexdigest() == digest, f"file-input sample digest mismatch: {name}")
            result[name] = (data, 0o644)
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
        is_static = args.target == STATIC_TARGET
        require(not is_static or args.variant == "slim", "musl archives are slim only")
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
        files = {
            **package_files(args.target, args.variant),
            **toolchain_notices(args.rust_notices, static=is_static),
        }
        if is_static:
            for name, digest in STATIC_NOTICE_HASHES.items():
                notice = read_file(ROOT / "toolchain-notices" / name)
                require(hashlib.sha256(notice).hexdigest() == digest,
                        f"static toolchain notice digest mismatch: {name}")
                files[f"toolchain/{name}"] = (notice, 0o644)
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
