#!/usr/bin/env python3
"""Verify and extract the exact reviewed Windows Slim ZIP. Execute nothing."""
import argparse
from hashlib import sha256
import io
from pathlib import Path
import runpy
import stat
import sys
import zipfile

HERE = Path(__file__).resolve().parent
STEM = "ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc"
SLIM = f"{STEM}-slim.zip"
WRAPPER = (7318637, "5f090911c49638eb222af0a365815b2fc91c705c17573b9fc33e4f4dfb99e608")
HELPER = (10936, "1360a5843dd2df6db13dcdfe1c1a030d16bccb51813c3a293ac22b6250626f84")
BUILD = (323, "911f83358d1c222beaa74b843e0fe50413d199d06e6c25aa695de404a6fe07f4")
INNER = (3473095, "edaa40bc1ec79880a19ad4c61b6900f13d384be9a6efccfdadd712fbf8a9f91d")
SIDECAR = (121, "fd549797a2025303b0b5bcea5928db9b4dcf62db89220e1d3595d8285731c6db")
PE = (1584640, "3b0bf2697db938ebaf1f33ee9f5b10ca3d29611b02a23466474b88b822d6c18d")
SIZES = {
    "BUILD.txt": BUILD[0],
    f"default/{STEM}.zip": 3843990,
    f"default/{STEM}.zip.sha256": 116,
    f"slim/{SLIM}": INNER[0],
    f"slim/{SLIM}.sha256": SIDECAR[0],
}
SAMPLES = {
    "hello.wasm": (107, "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5"),
    "hello.toybox": (166, "4620b90fb48d9ff16098d9661e0c5d0950d55337f46d4fda53f4f91228d1db3e"),
    "receipt.wasm": (276, "23fdc1bc97843caf42b86b9cd3ee9c26afbfc4168d99ff86a4acaa5d22a1b042"),
    "receipt.toybox": (132, "d08e0d09e92813619f775f7ddc8f99fc6afc740723f95f7c3679a629e5411a26"),
}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def verify(data, pin, label):
    need(len(data) == pin[0] and sha256(data).hexdigest() == pin[1],
         f"{label} does not match the reviewed bytes")
    return data


def read(path, pin, label):
    meta = path.lstat()
    need(stat.S_ISREG(meta.st_mode) and not getattr(meta, "st_file_attributes", 0)
         & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0) and meta.st_size == pin[0],
         f"{label} is not a regular file of the reviewed size")
    with path.open("rb") as source:
        return verify(source.read(pin[0] + 1), pin, label)


def prepare(wrapper, dest):
    read(HERE / "managed-first-run.py", HELPER, "walkthrough helper")
    data = read(wrapper, WRAPPER, "Actions wrapper")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries = z.infolist()
        need(len(entries) == len(SIZES) and {i.orig_filename for i in entries} == SIZES.keys(),
             "unexpected or duplicate wrapper members")
        for i in entries:
            need(i.filename == i.orig_filename and not i.is_dir()
                 and stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG)
                 and not i.flag_bits & 1
                 and i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                 and i.file_size == SIZES[i.orig_filename], "invalid wrapper member")
        def member(name, pin):
            with z.open(name) as source:
                return verify(source.read(pin[0] + 1), pin, name)
        build = member("BUILD.txt", BUILD)
        need(build.decode("ascii").splitlines()[:3] == [
            "Source commit: 91ba1a6fe556b378fdc8413715296d151cfcf413",
            "Target: x86_64-pc-windows-msvc",
            "Runner OS and architecture: Windows X64",
        ], "build provenance mismatch")
        inner = member(f"slim/{SLIM}", INNER)
        sidecar = member(f"slim/{SLIM}.sha256", SIDECAR)
    dest.mkdir()  # exclusive; never use any pre-existing directory
    archive = dest / SLIM
    for path, data in ((archive, inner), (dest / (SLIM + ".sha256"), sidecar)):
        with path.open("xb") as out:
            out.write(data)
    smoke = runpy.run_path(str(HERE / "smoke-package.py"))
    need(smoke["check_sidecar"](archive) == INNER[1], "Slim checksum mismatch")
    extracted = smoke["extract"](archive, dest)
    metadata, exe = smoke["inspect_package"](extracted, "slim")
    need(metadata["target"] == "x86_64-pc-windows-msvc"
         and metadata["binary"] == "bin/toyboxes.exe"
         and metadata["binary_sha256"] == PE[1], "wrong Windows executable metadata")
    read(exe, PE, "Windows executable")
    for name, pin in SAMPLES.items():
        read(extracted / "examples" / name, pin, name)
    return extracted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wrapper", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        extracted = prepare(args.wrapper, args.output_dir.absolute())
    except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Windows archive preparation failed: {error}\n")
    print(extracted)


if __name__ == "__main__":
    main()
