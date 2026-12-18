#!/usr/bin/env python3
"""Verify one existing Windows Default producer and copy only its exact PE."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
import zipfile

SOURCE = "02b7b7ea703dd1f3464d5fe1958bf57a20b7190c"
TARGET = "x86_64-pc-windows-msvc"
ROOT = f"ToyBoxes-0.1.0-alpha.1-{TARGET}"
BASE = ROOT + ".zip"
WRAPPER = (7477305, "d51db291bdd498d5700a98f1bd1b493380e13b1e622d2e58372e856e897800ec")
CANONICAL = (3923733, "7e17eedfb7f359af810717ff7d626d6f9a6893aca9743fe355e594ba2eb2b142")
BUILD = (323, "fa0907aa686c10f92bc0c64e6f623d711f11583113297ef778cf643ff45e7a03")
SIDECAR = (116, "5c0a3429589991b14db5145a65c83b0bd5af4f09dc68bf8d7ba37c8d7ebf6f0e")
PACKAGE = (330, "0efb04f15d7a98fe78014d7fd7700d551e98f40ad9add5c9e466a3435236b94e")
PE = (2003456, "071201737a41583a8f509647de6a48f717c73117b0bad3f3e75a79856cae4f69")
OUTER = {
    "BUILD.txt": BUILD[0],
    f"default/{BASE}": CANONICAL[0],
    f"default/{BASE}.sha256": SIDECAR[0],
    f"slim/{ROOT}-slim.zip": 3552020,
    f"slim/{ROOT}-slim.zip.sha256": 121,
}
PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", re.ASCII)
RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.I)
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
TOTAL_CAP = 8 << 20


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def ordinary(path, mode_check):
    meta = path.lstat()
    need(mode_check(meta.st_mode) and not getattr(meta, "st_file_attributes", 0) & REPARSE,
         "expected an ordinary owned path")
    return meta


def pinned(data, pin, label):
    need((len(data), hashlib.sha256(data).hexdigest()) == pin, f"wrong {label} bytes")
    return data


def member(archive, name, pin, label):
    with archive.open(name) as stream:
        return pinned(stream.read(pin[0] + 1), pin, label)


def layout(archive, flags):
    values = {}
    folded = set()
    total = 0
    for info in archive.infolist():
        name = info.filename
        parts = name.split("/")
        need(info.orig_filename == name and len(name) <= 218 and 1 <= len(parts) <= 9
             and all(PART.fullmatch(p) and not p.endswith(".") and not RESERVED.match(p)
                     for p in parts), "unexpected archive path")
        key = name.casefold()
        need(key not in folded and stat.S_ISREG(info.external_attr >> 16)
             and not info.external_attr & (REPARSE | 0x10)
             and info.compress_type == zipfile.ZIP_STORED and info.flag_bits == flags
             and 0 < info.file_size == info.compress_size, "unexpected archive member")
        folded.add(key)
        values[name] = info.file_size
        total += info.file_size
        need(len(values) <= 128 and total <= TOTAL_CAP, "archive bounds exceeded")
    for key in folded:
        parts = key.split("/")
        need(not any("/".join(parts[:i]) in folded for i in range(1, len(parts))),
             "archive entry used as a directory")
    return values


def extract(wrapper, scratch):
    ordinary(scratch, stat.S_ISDIR)
    need(wrapper.parent == scratch and ordinary(wrapper, stat.S_ISREG).st_size == WRAPPER[0],
         "expected the pinned wrapper in owned scratch")
    with wrapper.open("rb") as fd:
        data = pinned(fd.read(WRAPPER[0] + 1), WRAPPER, "wrapper")

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        need(layout(archive, 8) == OUTER, "unexpected authenticated wrapper inventory")
        build = member(archive, "BUILD.txt", BUILD, "producer receipt")
        need(build.startswith(f"Source commit: {SOURCE}\nTarget: {TARGET}\n".encode("ascii")),
             "unexpected producer source or target")
        inside = member(archive, f"default/{BASE}", CANONICAL, "canonical Default ZIP")
        sidecar = member(archive, f"default/{BASE}.sha256", SIDECAR, "Default sidecar")
        need(sidecar == f"{CANONICAL[1]}  {BASE}\n".encode("ascii"), "sidecar names wrong ZIP")

    with zipfile.ZipFile(io.BytesIO(inside)) as archive:
        names = layout(archive, 0)
        need(len(names) == 89 and all(name.startswith(f"{ROOT}/") for name in names),
             "wrong canonical Default archive root or count")
        pe_name = f"{ROOT}/bin/toyboxes.exe"
        need([name for name in names if name.endswith(".exe")] == [pe_name],
             "unexpected canonical executable inventory")
        meta = json.loads(member(archive, f"{ROOT}/PACKAGE.json", PACKAGE, "package metadata"))
        need(meta == {
            "binary": "bin/toyboxes.exe", "binary_sha256": PE[1], "image": {
                "format": "PE32+", "subsystem": "console",
            }, "package": "ToyBoxes", "schema_version": 1, "target": TARGET,
            "variant": "default", "version": "0.1.0-alpha.1",
        }, "unexpected canonical product or variant")
        executable = member(archive, pe_name, PE, "native executable")

    start = struct.unpack_from("<I", executable, 60)[0]
    need(executable.startswith(b"MZ") and 64 <= start <= len(executable) - 26
         and executable[start:start + 4] == b"PE\0\0"
         and struct.unpack_from("<H", executable, start + 4)[0] == 0x8664
         and struct.unpack_from("<H", executable, start + 24)[0] == 0x20B,
         "unexpected Windows x64 console PE image")
    destination = scratch / "toyboxes.exe"
    with destination.open("xb") as out:
        out.write(executable)
        out.flush()
        os.fsync(out.fileno())
    return {
        "source": SOURCE, "artifact": 17213721605, "wrapper": WRAPPER[1],
        "canonical_default": CANONICAL[1], "pe": PE[1], "pe_bytes": PE[0],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wrapper", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    try:
        record = extract(args.wrapper.absolute(), args.scratch.absolute())
    except ValueError as exc:
        sys.exit(f"Windows CSV archive verification failed: {exc}")
    except (OSError, KeyError, struct.error, zipfile.BadZipFile):
        sys.exit("Windows CSV archive verification failed: archive or file I/O")
    print("WINDOWS_CSV_ARCHIVE_VERIFIED " + json.dumps(record, separators=(",", ":"), sort_keys=True))


if __name__ == "__main__":
    main()
