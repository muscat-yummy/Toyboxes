#!/usr/bin/env python3
"""Verify pinned Actions ZIPs and stage only the exact Windows review inputs."""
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
COMMIT = "9ccf4a2c2d19941fb60e67e926baffef5f2c81a8"
RUN = 49983045533
TARGET = "x86_64-pc-windows-msvc"
WIN = "ToyBoxes-0.1.0-alpha.1-" + TARGET
PACK = "ToyBoxes-PocketPy-2.2.1-pack1.zip"
WIN_OUTER = "78431ae4494d9fd8d238ae4e644c459c93859a2624a379a461c8d3d9e086c2cd"
WIN_INNER = "2b8774e9a07bf84db1c7cf9b2c952a4c3d7055a9132e9f6176109fea87029e82"
PE = "43ab3fd2e62cfc7b0d7f451a5caf00f3d3cba4adbcd261d2122078949551f9b4"
PACK_OUTER = "3f1ec4036536423dacfa2553fea9f47451b1494798f8e8363fa91fb15828f607"
PACK_INNER = "3efa5e0ca714d9299453b9ede10b28fa683a614fbfefa353cb375423914526bd"


def require(ok):
    if not ok:
        raise ValueError("exact Windows detached Pack 1 intake verification failed")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def seal(data):
    return dict(bytes=len(data), sha256=sha(data))


def pin(data, length, digest):
    require(len(data) == length and sha(data) == digest)
    return data


def read(path, length, digest):
    require(stat.S_ISREG(path.lstat().st_mode))
    with path.open("rb") as f:
        return pin(f.read(length + 1), length, digest)


def wrapper(path, length, digest, names):
    data = read(path, length, digest)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        require(len(z.infolist()) == len(names) and set(z.namelist()) == set(names))
        for i in z.infolist():
            require(i.filename == i.orig_filename and stat.S_ISREG(i.external_attr >> 16)
                    and i.compress_type == zipfile.ZIP_STORED and i.flag_bits == 8
                    and i.file_size == i.compress_size == names[i.filename])
        # Never materialize or read the Default inner package.
        return {n: z.read(n) for n in names if not n.startswith("default/")}


def sidecar_matches(raw, digest, name):
    require(raw.decode("ascii").split() == [digest, name])


def windows(path):
    slim = WIN + "-slim"
    inner_name = "slim/" + slim + ".zip"
    sidecar = inner_name + ".sha256"
    outer = wrapper(path, 7337895, WIN_OUTER, {
        "BUILD.txt": 323, "default/" + WIN + ".zip": 3853614,
        "default/" + WIN + ".zip.sha256": 116, inner_name: 3482729, sidecar: 121,
    })
    b = outer["BUILD.txt"]
    lines = b.decode("ascii").splitlines()
    require(all(line in lines for line in (f"Source commit: {COMMIT}", f"Target: {TARGET}",
            "Runner OS and architecture: Windows X64", "release: 1.100.1",
            "commit-hash: 20ddd01716a87c0fcf06ae4752d85a4abc15bcdf")))
    encoded = pin(outer[inner_name], 3482729, WIN_INNER)
    sidecar_matches(outer[sidecar], WIN_INNER, slim + ".zip")
    members = runpy.run_path(str(ROOT / "research/linux-slim-archives/intake.py"))["members"]
    with zipfile.ZipFile(io.BytesIO(encoded)) as z:
        require(all(n.startswith(slim + "/") for n in members(z, 83, len(encoded))))
        metadata = z.read(slim + "/PACKAGE.json")
        require(json.loads(metadata) == {
            "binary": "bin/toyboxes.exe", "binary_sha256": PE,
            "image": {"format": "PE32+", "subsystem": "console"}, "package": "ToyBoxes",
            "schema_version": 1, "target": TARGET, "variant": "slim", "version": "0.1.0-alpha.1",
        })
        exe = pin(z.read(slim + "/bin/toyboxes.exe"), 1584640, PE)
    offset = int.from_bytes(exe[60:64], "little")
    require(exe[:2] == b"MZ" and 64 <= offset <= len(exe) - 94
            and exe[offset:offset + 6] == b"PE\0\0\x64\x86"
            and exe[offset + 24:offset + 26] == b"\x0b\x02"
            and exe[offset + 92:offset + 94] == b"\x03\x00")
    return exe, dict(artifact_id=17084148473, job_id=154071746799, target=TARGET,
                     variant="slim", wrapper={"bytes": 7337895, "sha256": WIN_OUTER},
                     inner_zip=seal(encoded), sidecar=seal(outer[sidecar]), build=seal(b),
                     package=seal(metadata), executable=seal(exe),
                     hosted_native_smoke="passed", hosted_preparation_retry_checked=True,
                     hosted_selective_stop_checked=False, hosted_address_space_limit_mib=None)


def package(path):
    sidecar = PACK + ".sha256"
    files = wrapper(path, 414451, PACK_OUTER, {PACK: 413999, sidecar: 100})
    pin(files[PACK], 413999, PACK_INNER)
    sidecar_matches(files[sidecar], PACK_INNER, PACK)
    verifier = runpy.run_path(str(ROOT / "scripts/smoke-python-pack.py"))["verify_pack"]
    read_sidecar = runpy.run_path(str(ROOT / "scripts/smoke-package.py"))["check_sidecar"]
    with tempfile.TemporaryDirectory(prefix="pack1-intake-") as temp:
        for n, data in files.items():
            with (Path(temp) / n).open("xb") as f:
                f.write(data)
        digest, inner = verifier(Path(temp) / PACK, PACK_INNER, read_sidecar)
    require(digest == PACK_INNER and len(inner) == 19)
    picked = {n: inner[k] for n, k in
              (("pocketpy.wasm", "pocketpy.wasm"), ("report.toybox", "examples/report.toybox"),
               ("main.py", "examples/main.py"))}
    return picked, dict(artifact_id=17083402548, job_id=154069064404, members=19,
                        wrapper={"bytes": 414451, "sha256": PACK_OUTER}, inner_zip=seal(files[PACK]),
                        sidecar=seal(files[sidecar]), manifest=seal(inner["PACK.json"]),
                        member_index=seal(inner["SHA256SUMS"]), hosted_pack_validation=True,
                        hosted_native_slim_runs=[])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--windows-wrapper", required=True, type=Path)
    p.add_argument("--pack-wrapper", required=True, type=Path)
    p.add_argument("--output-dir", required=True, type=Path)
    a = p.parse_args()
    exe, w = windows(a.windows_wrapper)
    files, pack = package(a.pack_wrapper)
    files["toyboxes.exe"] = exe
    a.output_dir.mkdir(mode=0o700, exist_ok=False)
    for n, data in sorted(files.items()):
        with (a.output_dir / n).open("xb") as f:
            f.write(data)
    print(json.dumps(dict(source_commit=COMMIT, run_id=RUN, windows=w, pack=pack,
                          staged_files={n: seal(b) for n, b in files.items()},
                          native_execution=False), sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
