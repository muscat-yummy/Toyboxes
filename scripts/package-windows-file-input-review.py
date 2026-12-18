#!/usr/bin/env python3
"""Re-root the exact official Windows MSVC Default archive and add pinned review examples."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import runpy
import stat
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
NAME = "ToyBoxes-Python-file-input-review-0019763-windows-x64"
BASE = "ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc"
COMMIT = "0019763fb89192fed2cc75296c9ddfcbdd49474b"
OUTER = "e199c6f10d439a63192ef0e5979c9512cdc062d9b0a0da2d46d97c6270513f26"
INNER = "d096597b38061e00cf2c119b11628a21da6b6ea9573e7e6853c434c07b545780"
SIDECAR = "40dfec37a4edc11b241a8684f5eadd45a336e6f14563818e814d23363abde991"
BUILD = "e135427cf004ea35f2998d87590c170ab4c5e40159c79c46ced26d84ef3e9d32"
PE = "39fd19b3b2147f79b26afab7380461c6b02b6e7b77deabfef8c866bcc1c4e546"
INVENTORY = "11545ee877f1f3e374f3b98a857f3ace72a15f16d00efb00eafc1b9da814d1dc"
ADD = {
    "FIRST-RUN.ja.md": "9864f81fcf5dc2f2b16c0c9bd738d814d7c1fb906b0d5fd1ab1c654a97e746e3",
    "examples/python/freezer-a.bin": "5122a3ed620e7fd953abcd1b692be8694fffd90971d649c96411ceab32f79b4b",
    "examples/python/freezer-b.bin": "c6c2353a9d498092e9d482b07eb14d256c09249980731b7ba1d51feaaaa85a7f",
    "examples/python/freezer-summary.py": "f8103b47d932851dbf6031eb4cd51fdfa45acf6d801fb5f147b4d371228ca6cf",
    "examples/python/freezer-summary.toybox": "1add4aefec6e8217e5bc7a00014e95295f5d41a3391374bacb9e18a7c68dff7b",
}


def need(test, message):
    if not test:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def seal(data):
    return dict(bytes=len(data), sha256=sha(data))


def read(path, maximum):
    need(stat.S_ISREG(path.lstat().st_mode), "input is not a regular file")
    with path.open("rb") as stream:
        blob = stream.read(maximum + 1)
    need(0 < len(blob) <= maximum, "input size exceeds bound")
    return blob


def pin(blob, size, checksum):
    need(len(blob) == size and sha(blob) == checksum, "provenance pin mismatch")
    return blob


def members(z, count, maximum, flags):
    rows = z.infolist()
    need(len(rows) == count and sum(i.file_size for i in rows) <= maximum
         and len({i.filename.casefold() for i in rows}) == count and not z.comment,
         "unexpected ZIP inventory")
    check_name = runpy.run_path(str(ROOT / "scripts/package.py"))["safe_archive_name"]
    for i in rows:
        check_name(i.filename)
        need(i.filename == i.orig_filename and stat.S_ISREG(i.external_attr >> 16)
             and i.compress_type == zipfile.ZIP_STORED and i.flag_bits == flags
             and i.file_size == i.compress_size and len(i.filename) <= 250,
             "unexpected ZIP member type")


def stock(path):
    outer = pin(read(path, 7406165), 7406165, OUTER)
    n = "default/" + BASE + ".zip"
    selected = "slim/" + BASE + "-slim.zip"
    sizes = {"BUILD.txt": 323, n: 3887237, n + ".sha256": 116,
             selected: 3517376, selected + ".sha256": 121}
    with zipfile.ZipFile(io.BytesIO(outer)) as z:
        members(z, 5, len(outer), 8)
        need({i.filename: i.file_size for i in z.infolist()} == sizes, "unexpected Actions layout")
        inner = pin(z.read(n), 3887237, INNER)
        sidecar = pin(z.read(n + ".sha256"), 116, SIDECAR)
        build = pin(z.read("BUILD.txt"), 323, BUILD)
        need(sidecar.decode("ascii").split() == [INNER, BASE + ".zip"], "original ZIP sidecar mismatch")
        lines = build.decode("ascii").splitlines()
        need(all(x in lines for x in (f"Source commit: {COMMIT}", "Target: x86_64-pc-windows-msvc",
                                     "commit-hash: 20ddd01716a87c0fcf06ae4752d85a4abc15bcdf",
                                     "release: 1.100.1")), "wrong checkout or compiler")
    files = {}
    listing = []
    with zipfile.ZipFile(io.BytesIO(inner)) as z:
        members(z, 83, len(inner), 0)
        for i in sorted(z.infolist(), key=lambda r: r.filename):
            need(i.filename.startswith(BASE + "/"), "original package root mismatch")
            name = i.filename[len(BASE) + 1:]
            mode = i.external_attr >> 16 & 0o777
            need(mode == (0o755 if name == "bin/toyboxes.exe" else 0o644), "unexpected original file mode")
            payload = z.read(i)
            listing.append(f"{mode:o} {len(payload)} {sha(payload)} {name}\n")
            files[name] = (payload, mode)
    need(sha("".join(listing).encode()) == INVENTORY, "original file inventory mismatch")
    exe = pin(files["bin/toyboxes.exe"][0], 1983488, PE)
    offset = int.from_bytes(exe[60:64], "little")
    need(exe[:2] == b"MZ" and 64 <= offset <= len(exe) - 94
         and exe[offset:offset + 6] == b"PE\0\0\x64\x86"
         and exe[offset + 24:offset + 26] == b"\x0b\x02"
         and exe[offset + 92:offset + 94] == b"\x03\x00", "wrong PE format")
    package = files["PACKAGE.json"][0]
    p = json.loads(package)
    need(p["binary_sha256"] == PE and p["binary"] == "bin/toyboxes.exe"
         and p["target"] == "x86_64-pc-windows-msvc" and p["variant"] == "default"
         and p["image"] == {"format": "PE32+", "subsystem": "console"},
         "package identity mismatch")
    return files, dict(source_commit=COMMIT, run_id=50200709302, job_id=154822160360,
                       artifact_id=17183648145, outer=seal(outer), inner=seal(inner),
                       original_sidecar=seal(sidecar), build=seal(build), package=seal(package),
                       executable=seal(exe), inventory_sha256=INVENTORY, stock_files=len(files))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--wrapper", required=True, type=Path)
    p.add_argument("--output-dir", required=True, type=Path)
    args = p.parse_args()
    files, original = stock(args.wrapper)
    additions = {}
    for name, checksum in ADD.items():
        source = "review/python-file-input-windows/" + name if name == "FIRST-RUN.ja.md" else name
        payload = read(ROOT / source, 64 * 1024)
        need(sha(payload) == checksum and name not in files, "review addition pin or filename mismatch")
        files[name] = (payload, 0o644)
        additions[name] = seal(payload)
    review = dict(schema_version=1, kind="derivative_review_package", original=original,
                  additions=additions, original_files_unchanged=True)
    files["REVIEW.json"] = ((json.dumps(review, indent=2, sort_keys=True) + "\n").encode(), 0o644)
    build = runpy.run_path(str(ROOT / "scripts/package.py"))["build"]
    args.output_dir.mkdir(mode=0o700, exist_ok=False)
    archive, sidecar = (args.output_dir / (NAME + s) for s in (".zip", ".zip.sha256"))
    with tempfile.TemporaryDirectory(prefix="rebuild-", dir=args.output_dir) as td:
        other, check = (Path(td) / (NAME + s) for s in (".zip", ".zip.sha256"))
        build(other, check, NAME, files)
        build(archive, sidecar, NAME, files)
        payload = read(archive, 5 * 1024**2)
        need(payload == read(other, 5 * 1024**2) and sidecar.read_bytes() == check.read_bytes(),
             "review archive serialization was not deterministic")
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        members(z, len(files), len(payload), 0)
        need(set(z.namelist()) == {NAME + "/" + name for name in files}, "wrong review file inventory")
        for name, (data, mode) in files.items():
            i = z.getinfo(NAME + "/" + name)
            need(z.read(i) == data and (i.external_attr >> 16 & 0o777) == mode, "review file changed")
    print(json.dumps(dict(archive=seal(payload), sidecar=seal(sidecar.read_bytes()),
                          members=len(files), original=original, additions=additions), sort_keys=True))


if __name__ == "__main__":
    main()
