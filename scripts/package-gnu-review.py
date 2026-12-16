#!/usr/bin/env python3
"""Wrap two exact existing GNU CI packages; test only their diagnostics."""
# SPDX-License-Identifier: MIT
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import runpy
import stat
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
SMOKE = runpy.run_path(str(HERE / "smoke-package.py"))
REVIEW = HERE.parent / "docs" / "gnu-review-transport-readme.md"
REVIEW_SHA = "4f8555aa8520df7871cb7a9f7ee9207a95ca9d7d9f474e1ffe6aa015e5b1a36d"
VERSION = "0.1.0-alpha.1"
TARGET = "x86_64-unknown-linux-gnu"
SOURCE = "9ca14a3a087a03ce64ef77ef5684b0d210e29fc1"
RUN = 49784781653
JOB = 153378520663
ARTIFACT = 16992283448
OUTER_BYTES = 8_029_461
OUTER_SHA = "88d35d1abad576da24a7fcb73de89a2582ef64dfa4bca221aa435eddc9175bd1"
TRANSPORT = "ToyBoxes-GNU-review-9ca14a3"
VARIANTS = {
    "default": (f"ToyBoxes-{VERSION}-{TARGET}.zip", "d3f4d15a7e15ad201d2d821fde483d55474124bd3273c7e44647986daf561cbb"),
    "slim": (f"ToyBoxes-{VERSION}-{TARGET}-slim.zip", "ed36442a38877f09b86b739a0f117adcc0646dda21105c5320011fa77bd5c79b"),
}
BINARIES = {
    "default": (2_326_672, "0e0c1453d9d2a5da06c51104e8541cc20266abc9198f57ea19c1ce8c9efc45fe"),
    "slim": (1_955_704, "abf707028afda90f0e2764bc96be0d7f112e8f5cdc2faab24f891c52ba60dd49"),
}
EPOCH = (1980, 1, 1, 0, 0, 0)
LIMIT_MIB = 128
MAX_INNER = 8 << 20


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def read_regular(path, cap):
    need(stat.S_ISREG(path.lstat().st_mode), "expected a regular local file")
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    need(0 < len(data) <= cap, "unexpected source size")
    return data


def member(archive, name, cap):
    matches = [entry for entry in archive.infolist() if entry.orig_filename == name]
    need(len(matches) == 1, f"expected exactly one trusted artifact member named {name}")
    entry = matches[0]
    kind = stat.S_IFMT(entry.external_attr >> 16)
    need(not entry.is_dir() and kind in (0, stat.S_IFREG)
         and entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
         and not (entry.flag_bits & 1) and 0 < entry.file_size <= cap,
         f"invalid artifact member type or size: {name}")
    with archive.open(entry) as stream:
        payload = stream.read(cap + 1)
    need(len(payload) == entry.file_size, "artifact member length warning")
    return payload


def hosted_members(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        permitted = {"BUILD.txt", "default/ELF-linkage.txt", "slim/ELF-linkage.txt"}
        for variant, (name, _) in VARIANTS.items():
            permitted.update({f"{variant}/{name}", f"{variant}/{name}.sha256"})
        need(sorted(archive.namelist()) == sorted(permitted), "unexpected hosted artifact inventory")
        build = member(archive, "BUILD.txt", 325)
        need(len(build) == 325, "unexpected source build receipt length")
        fields = build.decode("ascii").splitlines()
        need(f"Source commit: {SOURCE}" in fields and f"Target: {TARGET}" in fields
             and "Runner OS and architecture: Linux X64" in fields,
             "hosted build receipt does not identify the expected checkout and target")
        pin = "1.100.1"
        rust_commit = "20ddd01716a87c0fcf06ae4752d85a4abc15bcdf"
        need(f"release: {pin}" in fields and f"commit-hash: {rust_commit}" in fields
             and f"host: {TARGET}" in fields, "unexpected Rust toolchain in CI receipt")
        files = {}
        for variant, (name, expected) in VARIANTS.items():
            original = member(archive, f"{variant}/{name}", MAX_INNER)
            sidecar = member(archive, f"{variant}/{name}.sha256", 512)
            need(fingerprint(original) == expected
                 and sidecar in (f"{expected}  {name}\n".encode("ascii"),
                                 f"{expected}  {name}\r\n".encode("ascii")),
                 "canonical inner archive or sidecar differs from hosted receipt")
            files[name] = original
            files[name + ".sha256"] = sidecar
    return files, pin, rust_commit, {"bytes": len(build), "sha256": fingerprint(build)}


def write_new(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def check_commands(exe, root, scratch, variant):
    cwd = scratch / "operator-home"
    cwd.mkdir(mode=0o700)
    empty = cwd / "empty PATH"
    empty.mkdir(mode=0o700)
    home = cwd / "uninitialized-pool"
    env = {
        "HOME": str(cwd), "PATH": str(empty), "TMPDIR": str(cwd),
        "TOYBOXES_HOME": str(home), "LC_ALL": "C",
    }
    limit = SMOKE["linux_child_limit"](LIMIT_MIB)
    expected_details = {
        "schema_version": 1, "scope": "manifest_and_entry_metadata", "runtime_verified": False,
        "runtime": "wasm", "limits": {"memory": 8 << 20, "storage": 32 << 10, "cpu": 125},
        "fuel": 100_000, "filesystem": "none", "network": "deny", "restart": "never",
        "env_key_count": 0,
    }
    embedded = variant == "default"
    expected_doctor = {
        "schema_version": 1, "version": VERSION, "wasm": {"mode": "builtin"},
        "python": {"embedded": embedded, "override_state": "unset",
                   "selected": "embedded" if embedded else "unavailable"},
        "pool": {"home_source": "override", "status": "absent"},
    }

    def check(expected, *arguments):
        proc = subprocess.run([exe, *arguments, "--json"], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, check=False, timeout=10, preexec_fn=limit)
        need(proc.returncode == 0 and not proc.stderr and 0 < len(proc.stdout) <= 4096
             and len(proc.stdout.splitlines()) == 1, "diagnostic command did not return one success")
        need(json.loads(proc.stdout) == {"ok": True, "data": expected},
             "packaged command returned unexpected fields or exposed an unneeded field")
        need(not home.exists() and not (cwd / ".toyboxes").exists()
             and list(cwd.iterdir()) == [empty], "diagnostics altered the private test directory")

    manifest = root / "examples" / "hello.toybox"
    check(expected_doctor, "doctor")
    check(expected_details, "check-config", manifest, "--details")
    check("Configuration valid; guest not loaded", "check-config", manifest)
    return {"doctor": expected_doctor, "check_config_details": expected_details,
            "legacy_check_config": "unchanged", "pool_created": False}


def validate_packages(files, scratch):
    summary = {}
    tested_default = None
    for variant, (filename, pin) in VARIANTS.items():
        here = scratch / variant
        here.mkdir(mode=0o700)
        package = here / filename
        write_new(package, files[filename])
        write_new(here / (filename + ".sha256"), files[filename + ".sha256"])
        need(SMOKE["check_sidecar"](package) == pin, "inner checksum validation failed")
        root = SMOKE["extract"](package, here)
        metadata, exe = SMOKE["inspect_package"](root, variant)
        need(metadata["target"] == TARGET and metadata["version"] == VERSION, "unexpected GNU metadata")
        need((exe.stat().st_size, metadata["binary_sha256"]) == BINARIES[variant],
             "unexpected canonical executable identity")
        needed = SMOKE["linux_dependencies"](exe)
        summary[variant] = {
            "archive": filename, "archive_bytes": len(files[filename]), "archive_sha256": pin,
            "binary_bytes": exe.stat().st_size, "binary_sha256": metadata["binary_sha256"],
            "dynamic_dependencies": needed, "proof": check_commands(exe, root, here, variant),
        }
        need(package.read_bytes() == files[filename], "a canonical archive changed during verification")
        if variant == "default":
            tested_default = read_regular(exe, 16 << 20)
            need(fingerprint(tested_default) == metadata["binary_sha256"], "tested Default binary changed")
    return summary, tested_default


def json_bytes(info):
    return (json.dumps(info, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def review_archive(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, data in sorted(files.items()):
            item = zipfile.ZipInfo(f"{TRANSPORT}/{name}", EPOCH)
            item.create_system = 3
            item.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(item, data)
    return buffer.getvalue()


def build_transport(source, output, save_default):
    readme = read_regular(REVIEW, 12 << 10)
    readme.decode("utf-8")
    need(readme.endswith(b"\n") and b"\x00" not in readme and b"\r" not in readme
         and fingerprint(readme) == REVIEW_SHA, "invalid or modified review note")
    raw = read_regular(source, OUTER_BYTES)
    need(len(raw) == OUTER_BYTES and fingerprint(raw) == OUTER_SHA, "wrong exact GitHub artifact")
    files, rust_release, rust_commit, build_receipt = hosted_members(raw)
    with tempfile.TemporaryDirectory(prefix="toyboxes-review-check-") as temporary:
        information, tested_default = validate_packages(files, Path(temporary).resolve())
    report = {
        "schema_version": 1, "source_commit": SOURCE, "target": TARGET, "version": VERSION,
        "source_actions": {"run_id": RUN, "job_id": JOB, "artifact_id": ARTIFACT,
                           "artifact_bytes": OUTER_BYTES, "artifact_sha256": OUTER_SHA,
                           "rust_release": rust_release, "rust_commit": rust_commit,
                           "build_receipt": build_receipt},
        "transport": {"not_a_release": True, "compression": "stored"},
        "local_diagnostic_scope": {"platform": "Linux x86-64 GNU", "per_child_as_mib": LIMIT_MIB,
                                   "guest_executed": False, "other_platforms_checked": False},
        "packages": information,
    }
    files["BUILD.json"] = json_bytes(report)
    files["REVIEW.md"] = readme
    result = review_archive(files)
    need(result == review_archive(files), "transport encoding was not reproducible")
    with zipfile.ZipFile(io.BytesIO(result)) as archive:
        need(sorted(archive.namelist()) == [f"{TRANSPORT}/{name}" for name in sorted(files)],
             "transport unexpectedly contains other files")
        for name, data in files.items():
            need(member(archive, f"{TRANSPORT}/{name}", len(data)) == data,
                 "transport did not preserve exact input bytes")
    output.mkdir(mode=0o700)
    target = output / (TRANSPORT + ".zip")
    digest = fingerprint(result)
    write_new(target, result)
    write_new(output / (target.name + ".sha256"), f"{digest}  {target.name}\n".encode("ascii"))
    if save_default is not None:
        write_new(save_default, tested_default)
        save_default.chmod(0o700)
    return {"archive": target.name, "archive_bytes": len(result), "archive_sha256": digest,
            "member_count": len(files), **report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github-artifact", required=True, type=Path, help="exact reviewed offline Actions artifact ZIP")
    parser.add_argument("--output-dir", required=True, type=Path, help="new operator-selected directory")
    parser.add_argument("--save-default", type=Path, help="optional fresh private file for tested Default ELF")
    args = parser.parse_args()
    try:
        need(sys.platform == "linux" and platform.machine().lower() in {"x86_64", "amd64"}
             and os.geteuid() != 0, "expected an unprivileged native Linux x86-64 reviewer")
        need(not os.path.lexists(args.output_dir), "use a new output directory")
        if args.save_default is not None:
            need(not os.path.lexists(args.save_default) and args.save_default.parent.is_dir(),
                 "save the tested Default binary to a new file in an existing private directory")
        print(json_bytes(build_transport(args.github_artifact, args.output_dir, args.save_default)).decode("utf-8"),
              end="")
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        sys.exit(f"Review transport verification failed: {error}")


if __name__ == "__main__":
    main()
