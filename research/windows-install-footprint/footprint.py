#!/usr/bin/env python3
"""Account for the exact official Windows native and Pack 1 payloads; no extraction."""
import argparse
import io
import json
from pathlib import Path
import runpy
import zipfile

REPO = Path(__file__).resolve().parents[2]
verified = runpy.run_path(str(REPO / "scripts/prepare-windows-detached-pack-review.py"))
members = runpy.run_path(str(REPO / "research/linux-slim-archives/intake.py"))["members"]
require, sha, seal, pin = (verified[k] for k in ("require", "sha", "seal", "pin"))
WIN, PACK = (verified[k] for k in ("WIN", "PACK"))
PACK_ROOT = PACK.removesuffix(".zip")
TARGET = verified["TARGET"]
NATIVE = {
    "default": (3853614, "a31fa8cb22ae6355c8f5208a6db6b517f16d4a6f00f7b05eaee776bd2017e1f9",
                1956352, "240fb66caf84237c3b2bcf9fd69184a7d669c479aadc964780d1aff2556c045e"),
    "slim": (3482729, verified["WIN_INNER"], 1584640, verified["PE"]),
}


def archive(payload, root, count):
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        names = members(z, count, len(payload))
        require(all(n.startswith(root + "/") for n in names))
        require(len({n.casefold() for n in names}) == count)
        return {n[len(root) + 1:]: z.read(n) for n in sorted(names)}


def shape(payload, files):
    return {"canonical_zip": seal(payload), "regular_files": len(files),
            "extracted_regular_file_bytes": sum(map(len, files.values()))}


def inspect_windows(path):
    names = {}
    for kind in NATIVE:
        root = WIN if kind == "default" else WIN + "-slim"
        names[kind] = root, kind + "/" + root + ".zip"
    outer = verified["read"](path, 7337895, verified["WIN_OUTER"])
    contents, reports = {}, {}
    with zipfile.ZipFile(io.BytesIO(outer)) as z:
        expected = {"BUILD.txt"}
        for root, entry in names.values():
            expected.update((entry, entry + ".sha256"))
        require(members(z, 5, len(outer)) == expected)
        build = z.read("BUILD.txt")
        require(len(build) == 323)
        lines = build.decode("ascii").splitlines()
        require(all(line in lines for line in (
            f"Source commit: {verified['COMMIT']}", f"Target: {TARGET}",
            "Runner OS and architecture: Windows X64", "release: 1.100.1",
            "commit-hash: 20ddd01716a87c0fcf06ae4752d85a4abc15bcdf",
        )))
        for kind, (root, entry) in names.items():
            size, digest, exe_size, exe_sha = NATIVE[kind]
            raw = pin(z.read(entry), size, digest)
            verified["sidecar_matches"](z.read(entry + ".sha256"), digest, root + ".zip")
            files = archive(raw, root, 83)
            meta = json.loads(files["PACKAGE.json"])
            require(meta == {
                "binary": "bin/toyboxes.exe", "binary_sha256": exe_sha,
                "image": {"format": "PE32+", "subsystem": "console"}, "package": "ToyBoxes",
                "schema_version": 1, "target": TARGET, "variant": kind, "version": "0.1.0-alpha.1",
            })
            exe = pin(files["bin/toyboxes.exe"], exe_size, exe_sha)
            offset = int.from_bytes(exe[60:64], "little")
            require(exe[:2] == b"MZ" and 64 <= offset <= len(exe) - 94
                    and exe[offset:offset + 6] == b"PE\x00\x00\x64\x86"
                    and exe[offset + 24:offset + 26] == b"\x0b\x02"
                    and exe[offset + 92:offset + 94] == b"\x03\x00")
            contents[kind] = files
            reports[kind] = {**shape(raw, files), "pe": seal(exe)}
    return contents, reports, seal(outer)


def inspect_pack(path):
    known = runpy.run_path(str(REPO / "scripts/smoke-python-pack.py"))
    outer = verified["read"](path, 414451, verified["PACK_OUTER"])
    with zipfile.ZipFile(io.BytesIO(outer)) as z:
        require(members(z, 2, len(outer)) == {PACK, PACK + ".sha256"})
        raw = pin(z.read(PACK), 413999, verified["PACK_INNER"])
        verified["sidecar_matches"](z.read(PACK + ".sha256"), known["digest"](raw), PACK)
    files = archive(raw, PACK_ROOT, 19)
    require(files.keys() == known["REQUIRED"])
    index = "".join(f"{sha(data)}  {name}\n" for name, data in files.items()
                    if name != "SHA256SUMS").encode("ascii")
    require(files["SHA256SUMS"] == index and sha(index) == known["INDEX_SHA"])
    require(json.loads(files["PACK.json"]) == known["EXPECTED_METADATA"])
    require(all(sha(files[n]) == h for n, h in known["LICENSES"].items()))
    guest = pin(files[known["GUEST"]], known["GUEST_BYTES"], known["GUEST_SHA"])
    return files, {**shape(raw, files), "wasm_guest": seal(guest)}, seal(outer)


def duplicates(default, slim, pack):
    require(default.keys() == slim.keys())
    common = [k for k in slim if default[k] == slim[k]]
    license_pairs = {}
    for name in pack:
        if name == "LICENSE" or name.startswith("licenses/"):
            counterpart = name if name == "LICENSE" else "runtimes/python/" + name
            require(pack[name] == slim[counterpart])
            license_pairs[name] = len(pack[name])

    exact_pairs = [(k, n) for k, b in pack.items() for n, v in slim.items() if v == b]
    require(set(exact_pairs) == {(n, n if n == "LICENSE" else "runtimes/python/" + n)
                                 for n in license_pairs})
    text_pairs = {}
    for name in ("examples/main.py", "examples/report.toybox", "examples/csv_report.py",
                 "examples/csv-report.toybox", "README.md"):
        counterpart = ("docs/python-pack-readme.md" if name == "README.md"
                       else name.replace("examples/", "examples/python/", 1))
        windows_text, pack_text = slim[counterpart], pack[name]
        require(windows_text != pack_text and windows_text.replace(b"\r\n", b"\n") == pack_text)
        text_pairs[name] = {"windows_bytes": len(windows_text), "pack_bytes": len(pack_text)}
    return {
        "default_slim_same_path_identical_files": len(common),
        "default_slim_same_path_identical_bytes": sum(len(slim[k]) for k in common),
        "slim_pack_byte_identical_license_pairs": len(license_pairs),
        "slim_pack_license_bytes_counted_in_each": sum(license_pairs.values()),
        "slim_pack_text_equal_after_crlf_to_lf_only": text_pairs,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--windows-wrapper", type=Path, required=True)
    p.add_argument("--pack-wrapper", type=Path, required=True)
    args = p.parse_args()
    try:
        windows, reports, wrapper = inspect_windows(args.windows_wrapper)
        pack, pack_report, pack_wrapper = inspect_pack(args.pack_wrapper)
        d, s = reports["default"], reports["slim"]
        combined = {"canonical_zip_bytes": s["canonical_zip"]["bytes"] + pack_report["canonical_zip"]["bytes"],
                    **{k: s[k] + pack_report[k] for k in ("regular_files", "extracted_regular_file_bytes")}}
        guest_occurrences = {name: files["bin/toyboxes.exe"].count(pack["pocketpy.wasm"])
                             for name, files in windows.items()}
        require(guest_occurrences == {"default": 1, "slim": 0})
        result = {
            "producer_source": verified["COMMIT"], "producer_run": verified["RUN"],
            "windows_artifact": {"id": 17084148473, "job": 154071746799, "wrapper": wrapper},
            "pack_artifact": {"id": 17083402548, "job": 154069064404, "wrapper": pack_wrapper},
            **reports, "pack": pack_report, "slim_plus_pack": combined,
            "slim_plus_pack_minus_default": {
                "canonical_zip_bytes": combined["canonical_zip_bytes"] - d["canonical_zip"]["bytes"],
                "extracted_regular_file_bytes": (combined["extracted_regular_file_bytes"]
                                                 - d["extracted_regular_file_bytes"]),
            },
            "exact_pack_guest_blob_occurrences_in_pe": guest_occurrences,
            "duplicates": duplicates(windows["default"], windows["slim"], pack),
            "executed_native_or_guest": False,
        }
    except (ValueError, OSError, TypeError, KeyError, zipfile.BadZipFile):
        p.exit(1, "Exact Windows archive accounting refused the supplied inputs.\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
