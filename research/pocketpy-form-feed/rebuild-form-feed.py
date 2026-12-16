#!/usr/bin/env python3
"""Offline stock reproduction and two independent detached candidate builds."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parents[1] / "runtimes/python"
PINS = {
    "rebuild.py": "c7a89d424a491782c2eece8b533024f2f04f1d6ba37622acbdc3e888b0705ed5",
    "pocketpy.wasm": "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c",
    "guest.c": "32cc000b85a253beadb9499a35fa3ce6816abf8d940498cafe529330d7e69cab",
    "deny.c": "1303d28e5aba8f1fad696a042b525c52d6800a1b5d871fe5bca86d542e675c86",
    "csv.py": "44f8b78a3ff3b7209071962236980f423efc414d070b99360f981eb4892f270f",
}
ARCHIVES = (
    "077a6df5d9adc5bdcb1f1f59f9e5910ee2d1b16ab62816f58b1d152baaa20287",
    "92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72",
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pocketpy", type=Path)
    parser.add_argument("sdk", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    archives = [p.resolve(strict=True) for p in (args.pocketpy, args.sdk)]
    for path, expected in zip(archives, ARCHIVES, strict=True):
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                parser.error("Archive digest mismatch")
    sources = {name: (RUNTIME / name).read_bytes() for name in PINS}
    if {name: sha(data) for name, data in sources.items()} != PINS:
        parser.error("Original runtime input digest mismatch")
    patch = (HERE / "quote-json.py").read_bytes()
    marker = b"        embed_csv(root)\n"
    stock = sources["rebuild.py"]
    if stock.count(marker) != 1:
        parser.error("Unexpected build patch point")
    candidate = patch + b"\n\n" + stock.replace(marker, marker + b"        patch(root)\n")
    output = args.out_dir.absolute()
    if output.exists() or output.is_symlink():
        parser.error("use a new output directory")
    with TemporaryDirectory() as d:
        stage = Path(d)
        for name, data in sources.items():
            if name != "rebuild.py":
                (stage / name).write_bytes(data)
        results = []
        for idx, recipe in enumerate((stock, candidate, candidate)):
            (stage / "rebuild.py").write_bytes(recipe)
            artifact = stage / f"artifact-{idx}.wasm"
            subprocess.run([sys.executable, stage / "rebuild.py", *archives,
                            "--out", artifact], check=True)
            results.append(artifact.read_bytes())
    if results[0] != sources["pocketpy.wasm"] or results[1] != results[2]:
        parser.error("stock or candidate reproducibility did not hold")
    if results[0] == results[1]:
        parser.error("candidate unexpectedly equals stock")
    receipt = dict(stock_sha256=sha(results[0]), candidate_sha256=sha(results[1]),
                   candidate_bytes=len(results[1]), candidate_builds=2, recipe_sha256=sha(candidate),
                   patch_sha256=sha(patch), runtime_inputs=PINS, archive_sha256=ARCHIVES)
    output.mkdir(mode=0o700)
    with (output / "pocketpy-form-feed.wasm").open("xb") as stream:
        stream.write(results[1])
    with (output / "build.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(receipt, stream, indent=2, sort_keys=True)
        stream.write("\n")


if __name__ == "__main__":
    main()
