#!/usr/bin/env python3
"""Wrap the verified static Slim inner ZIP in the separate review transport."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUTER = "ToyBoxes-static-slim-review-b9566787"
INNER_ROOT = "ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-musl-slim"
INNER = INNER_ROOT + ".zip"
SUM = INNER + ".sha256"
PUBLIC_COMMIT = "b9566787e7917637cdf1dee2f3dd10147dcc1d87"
LOCAL_COMMIT = "2a890857e6809648bc73121b61ee09adca44503f"
SOURCE_TREE = "7003646dad1dcc54e1bdcfb93568ec6659b7c129"
CARGO_LOCK = "8c9620ac8e4295cce948ae2a4c002cfa04c7bdaa96d37b94d63dee84428a1b05"
PACKAGE_SCRIPT = "9d95080aeab2e85d773257d0ce6ba35d840c21bc6efc2929063d2431a0410ba7"
RUST_COMMIT = "20ddd01716a87c0fcf06ae4752d85a4abc15bcdf"
RUST_NOTICE = "626556344c12679d7cab2c1aa2ce80de01937b62c2c88c62f0650a469be18799"
BINARY_SHA = "308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405"
BINARY_SIZE = 2044768
INNER_SHA = "2c521a0b440c5f66c1944d6a895b8e9d7c994fac8a09bf6fe8b2864e05b71813"
INNER_SIZE = 3955475
OLD_BINARY_SHA = "6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4"
OLD_INNER_SHA = "4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43"
EPOCH = (1980, 1, 1, 0, 0, 0)


def need(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_regular(path, cap):
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= cap,
         f"expected bounded regular file: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    need(len(data) == info.st_size and len(data) <= cap, f"file changed during read: {path.name}")
    return data


def canonical_pair(directory):
    package = read_regular(directory / INNER, INNER_SIZE)
    checksum = read_regular(directory / SUM, 256)
    need(len(package) == INNER_SIZE and sha(package) == INNER_SHA,
         "canonical inner is not the verified review candidate")
    need(checksum == f"{INNER_SHA}  {INNER}\n".encode("ascii"),
         "canonical checksum sidecar differs")
    return package, checksum


def inspect_canonical(package):
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        prefix = INNER_ROOT + "/"
        record = json.loads(archive.read(prefix + "PACKAGE.json"))
        expected_image = {"format": "ELF64", "libc": "musl", "linkage": "static", "loader": None}
        need(record.get("package") == "ToyBoxes" and record.get("version") == "0.1.0-alpha.1"
             and record.get("variant") == "slim" and record.get("target") == "x86_64-unknown-linux-musl"
             and record.get("binary") == "bin/toyboxes" and record.get("image") == expected_image
             and record.get("binary_sha256") == BINARY_SHA, "unexpected canonical manifest")
        entry = archive.getinfo(prefix + "bin/toyboxes")
        need(entry.file_size == BINARY_SIZE and entry.external_attr == (stat.S_IFREG | 0o755) << 16
             and sha(archive.read(entry)) == BINARY_SHA, "unexpected binary, size or execute permission")
        notice = archive.read(prefix + "toolchain/Rust-COPYRIGHT-library.html")
        need(sha(notice) == RUST_NOTICE, "unexpected Rust standard-library notice")


def build_record():
    record = {
        "schema_version": 1, "kind": "review-only",
        "source": {"repository": "https://github.com/muscat-yummy/Toyboxes",
                   "public_commit": PUBLIC_COMMIT, "local_build_commit": LOCAL_COMMIT,
                   "tree": SOURCE_TREE, "cargo_lock_sha256": CARGO_LOCK},
        "toolchain": {
            "rustc_release": "1.100.1", "rustc_commit": RUST_COMMIT, "llvm_version": "23.1.5",
            "host": "x86_64-unknown-linux-gnu", "target": "x86_64-unknown-linux-musl", "linker": "rust-lld",
            "rust_std_notice_sha256": RUST_NOTICE,
        },
        "build": {"profile": "release", "default_features": False, "locked": True, "offline": True},
        "binary": {"archive_path": "bin/toyboxes", "sha256": BINARY_SHA, "bytes": BINARY_SIZE},
        "canonical_zip": {"name": INNER, "sha256": INNER_SHA, "bytes": INNER_SIZE,
                          "packaging_script_sha256": PACKAGE_SCRIPT, "matching_packaging_runs": 2},
        "earlier_static_reference": {"binary_sha256": OLD_BINARY_SHA, "archive_sha256": OLD_INNER_SHA,
                                     "binary_bytes": 2042240, "archive_bytes": 3887375},
    }
    return (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("ascii")


def wrap(inner, repeated):
    need(inner.resolve(strict=True) != repeated.resolve(strict=True)
         and not (inner / INNER).samefile(repeated / INNER),
         "pass two independently created canonical directories")
    a, b = canonical_pair(inner), canonical_pair(repeated)
    need(a == b, "independent canonical package bytes differ")
    archive, checksums = a
    inspect_canonical(archive)
    note = read_regular(ROOT / "docs/static-review-transport-readme.md", 65536)
    members = {"BUILD.json": build_record(), "REVIEW.md": note, INNER: archive, SUM: checksums}
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as out:
        for name, contents in sorted(members.items()):
            info = zipfile.ZipInfo(f"{OUTER}/{name}", date_time=EPOCH)
            info.create_system = 3
            info.create_version = info.extract_version = 20
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            out.writestr(info, contents)
    return data.getvalue()


def write_output(directory, data):
    directory.mkdir(parents=True, exist_ok=True)
    need(stat.S_ISDIR(directory.lstat().st_mode), "use a plain trusted output directory")
    zip_path = directory / f"{OUTER}.zip"
    sum_path = directory / f"{OUTER}.zip.sha256"
    written = []
    try:
        for path, payload in ((zip_path, data), (sum_path, f"{sha(data)}  {zip_path.name}\n".encode("ascii"))):
            with path.open("xb") as file:
                written.append(path)
                file.write(payload)
    except BaseException:
        for path in reversed(written):
            path.unlink(missing_ok=True)
        raise
    return zip_path, sum_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inner-dir", type=Path, required=True, help="first verified canonical package directory")
    parser.add_argument("--repeat-inner-dir", type=Path, required=True, help="second independent canonical package directory")
    parser.add_argument("--output-dir", type=Path, required=True, help="new review location; never overwrite files")
    args = parser.parse_args()
    try:
        for path in write_output(args.output_dir, wrap(args.inner_dir, args.repeat_inner_dir)):
            print(path)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(1, f"package-static-review: {error}\n")


if __name__ == "__main__":
    main()
