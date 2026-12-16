#!/usr/bin/env python3
"""Build the offline ToyBoxes PocketPy 2.2.1 pack from a trusted checkout."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = "runtimes/python"
PACK = "ToyBoxes-PocketPy"
VERSION = "2.2.1"
REVISION = 1
STEM = f"{PACK}-{VERSION}-pack{REVISION}"
EPOCH = (1980, 1, 1, 0, 0, 0)
GUEST = "pocketpy.wasm"
GUEST_SIZE = 370569
GUEST_SHA256 = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
INVENTORY_SHA256 = "22f3b83877e41a131d70ed67888601336f5c64253abf13bd3ca1a0b5dd1338d8"
# The detached member inventory seals the published pack name/content pair.
# A reviewed content change needs a new pack revision and seal.
PACK_SUMS_SHA256 = "67e2156e95252aa27241a97cb31f3f508d8eb2f940a9b906918b99911c3c92bb"
MIT_SHA256 = "e8f72e5c52c02d3f6131d3a5257545bd40d840344c704f6254c03cb19095759c"
IMPORTS = tuple(f"toyboxes.{name}" for name in ("env", "log", "read", "source", "write"))
LICENSES = (
    "OpenLibm.txt", "PocketPy.txt", "Wuffs.txt", "Zig.txt", "cloudlibc.txt",
    "compiler-rt.txt", "dlmalloc.txt", "musl.txt", "wasi-libc-MIT.txt", "wasi-libc.txt",
)
EXAMPLES = ("main.py", "report.toybox", "csv_report.py", "csv-report.toybox")
TEXT_LIMIT = 65536


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def plain_path(metadata, predicate):
    return predicate(metadata.st_mode) and not (
        getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def directory(relative):
    path = ROOT
    for part in Path(relative).parts:
        path /= part
        require(plain_path(path.lstat(), stat.S_ISDIR), f"{relative} is not a plain directory")
    return path


def read_checkout(relative, limit=TEXT_LIMIT):
    relative = Path(relative)
    path = directory(relative.parent) / relative.name
    before = path.lstat()
    require(plain_path(before, stat.S_ISREG), f"{relative} is not a regular file")
    require(0 < before.st_size <= limit, f"unexpected file size: {relative}")
    # Trusted checkout only. Where available, do not follow a last-component
    # replacement symlink or block waiting for a replacement FIFO.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as file:
        opened = os.fstat(file.fileno())
        require(plain_path(opened, stat.S_ISREG) and os.path.samestat(before, opened),
                f"file changed before read: {relative}")
        data = file.read(limit + 1)
        after = os.fstat(file.fileno())
    require(len(data) == before.st_size == after.st_size
            and before.st_mtime_ns == after.st_mtime_ns,
            f"file changed during read: {relative}")
    return data


def lf_text(relative):
    text = read_checkout(relative).decode("utf-8")
    require("\0" not in text, f"unexpected NUL in text: {relative}")
    return text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def checksum_lines(files):
    return "".join(f"{digest(data)}  {name}\n"
                   for name, data in sorted(files.items())).encode("ascii")


def collect_members():
    source_inventory = read_checkout(f"{RUNTIME}/SHA256SUMS")
    require(digest(source_inventory) == INVENTORY_SHA256,
            "guest source inventory differs from reviewed pack1 (use a trusted LF checkout)")
    # The exact source inventory is pinned. Verify that it names all and only
    # the expected notices, then hash the actual, unmodified notice bytes.
    claims = {}
    for line in source_inventory.decode("ascii").splitlines():
        sha, name = line.split("  ", 1)
        require(name not in claims, "duplicate path in reviewed source inventory")
        claims[name] = sha
    expected = {f"licenses/{name}" for name in LICENSES}
    require({name for name in claims if name.startswith("licenses/")} == expected,
            "license coverage differs from reviewed pack1")
    require({p.name for p in directory(f"{RUNTIME}/licenses").iterdir()} == set(LICENSES),
            "runtime license directory differs from reviewed pack1")
    members = {}
    for name in sorted(expected):
        notice = read_checkout(f"{RUNTIME}/{name}")
        require(digest(notice) == claims[name], f"runtime notice digest mismatch: {name}")
        members[name] = notice

    guest = read_checkout(f"{RUNTIME}/{GUEST}", GUEST_SIZE)
    require(guest.startswith(b"\0asm\x01\0\0\0"), "expected an executable core Wasm v1 module")
    require(len(guest) == GUEST_SIZE and digest(guest) == GUEST_SHA256 == claims.get(GUEST),
            "guest differs from reviewed pack1")
    members[GUEST] = guest

    license_text = read_checkout("LICENSE")
    require(digest(license_text) == MIT_SHA256, "ToyBoxes LICENSE differs from reviewed pack1")
    members["LICENSE"] = license_text
    members["README.md"] = lf_text("docs/python-pack-readme.md")
    for name in EXAMPLES:
        members[f"examples/{name}"] = lf_text(f"examples/python/{name}")

    metadata = {
        "schema_version": 1, "pack": PACK, "pack_revision": REVISION,
        "pocketpy_version": VERSION, "runtime": "python", "module_format": "wasm-core",
        "guest": GUEST, "guest_sha256": GUEST_SHA256, "guest_bytes": GUEST_SIZE,
        "required_imports": IMPORTS,
    }
    members["PACK.json"] = (json.dumps(metadata, sort_keys=True, indent=2) + "\n").encode("ascii")
    sums = checksum_lines(members)
    require(digest(sums) == PACK_SUMS_SHA256,
            f"contents differ from reviewed {STEM}; use a new pack revision and seal")
    members["SHA256SUMS"] = sums
    return members


def archive_bytes(members):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, data in sorted(members.items()):
            info = zipfile.ZipInfo(f"{STEM}/{name}", date_time=EPOCH)
            info.create_system = 3
            info.create_version = info.extract_version = 20
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, data)
    return output.getvalue()


def write_output(output_dir, data):
    output_dir.mkdir(parents=True, exist_ok=True)
    require(plain_path(output_dir.lstat(), stat.S_ISDIR), "output is not a plain directory")
    zip_path = output_dir / f"{STEM}.zip"
    hash_path = output_dir / f"{STEM}.zip.sha256"
    sidecar = f"{digest(data)}  {zip_path.name}\n".encode("ascii")
    created = []
    try:
        for path, content in ((zip_path, data), (hash_path, sidecar)):
            with path.open("xb") as file:
                created.append(path)
                file.write(content)
    except BaseException:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise
    return zip_path, hash_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path,
                        help="trusted writable location; never overwrite existing outputs")
    args = parser.parse_args()
    try:
        for path in write_output(args.output_dir, archive_bytes(collect_members())):
            print(path)
    except (OSError, ValueError) as error:
        parser.exit(1, f"package-python-pack: {error}\n")


if __name__ == "__main__":
    main()
