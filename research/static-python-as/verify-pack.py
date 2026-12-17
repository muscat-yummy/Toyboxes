#!/usr/bin/env python3
"""Validate exact official 49983045533 Pack 1 wrapper, without running any guest."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import runpy
import stat
import tempfile
import zipfile

RUN = 49983045533
COMMIT = "9ccf4a2c2d19941fb60e67e926baffef5f2c81a8"
ARTIFACT = 17083402548
JOB = 154069064404
WRAPPER_SHA = "3f1ec4036536423dacfa2553fea9f47451b1494798f8e8363fa91fb15828f607"
INNER_SHA = "3efa5e0ca714d9299453b9ede10b28fa683a614fbfefa353cb375423914526bd"
NAME = "ToyBoxes-PocketPy-2.2.1-pack1.zip"
STATIC = Path("../linux-slim-archives/provenance.json")


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def check(ok):
    if not ok:
        raise ValueError("exact Pack 1 provenance check failed")


def sized(data):
    return {"bytes": len(data), "sha256": hash_bytes(data)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wrapper", required=True, type=Path)
    args = parser.parse_args()
    check(stat.S_ISREG(args.wrapper.lstat().st_mode))
    with args.wrapper.open("rb") as fh:
        outer = fh.read(414452)
    check(len(outer) == 414451 and hash_bytes(outer) == WRAPPER_SHA)
    lengths = {NAME: 413999, NAME + ".sha256": 100}
    materials = {}
    with zipfile.ZipFile(io.BytesIO(outer)) as z:
        check(len(z.infolist()) == 2 and set(z.namelist()) == set(lengths))
        for i in z.infolist():
            check(i.orig_filename == i.filename
                  and stat.S_ISREG(i.external_attr >> 16)
                  and i.compress_type == zipfile.ZIP_STORED and i.flag_bits == 8
                  and i.file_size == i.compress_size == lengths[i.filename])
            materials[i.filename] = z.read(i)
    check(hash_bytes(materials[NAME]) == INNER_SHA
          and materials[NAME + ".sha256"].decode("ascii").split() == [INNER_SHA, NAME])

    here = Path(__file__).resolve().parent
    scripts = here.parent.parent / "scripts"
    pack = runpy.run_path(str(scripts / "smoke-python-pack.py"))
    sidecar = runpy.run_path(str(scripts / "smoke-package.py"))["check_sidecar"]
    with tempfile.TemporaryDirectory(prefix="pack1-static-") as temp:
        stage = Path(temp)
        for name, blob in materials.items():
            with (stage / name).open("xb") as fh:
                fh.write(blob)
        digest, inner = pack["verify_pack"](stage / NAME, INNER_SHA, sidecar)
    check(digest == INNER_SHA and len(inner) == 19)
    static_receipt = (here / STATIC).read_bytes()
    ref = json.loads(static_receipt)
    check(ref["source_commit"] == COMMIT and ref["run_id"] == RUN
          and ref["arms"]["musl"]["artifact_id"] == 17083964028)
    print(json.dumps({
        "source_commit": COMMIT, "run_id": RUN, "artifact_id": ARTIFACT, "job_id": JOB,
        "wrapper": sized(outer), "inner_zip": sized(materials[NAME]),
        "sidecar": sized(materials[NAME + ".sha256"]), "members": len(inner),
        "pack_files": {name: sized(inner[name]) for name in
                       ("PACK.json", "SHA256SUMS", "pocketpy.wasm",
                        "examples/report.toybox", "examples/main.py")},
        "static_slim_provenance": {"relative": STATIC.as_posix(), "sha256": hash_bytes(static_receipt)},
        "hosted_pack_validation": True, "hosted_native_slim_runs": [],
        "local_native_execution": False,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
