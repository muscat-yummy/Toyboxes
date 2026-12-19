#!/usr/bin/env python3
"""Witness one normal paired-input run of a pinned Windows package."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

SOURCE = Path(__file__).resolve().parent.parent
STEM = "ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc"
WRAPPER = (7630677, "9ebff015d7e5ccb73657e8d3c9c4bea4855e4bd4edd2a747ed015a078580be71")
PINNED_SMOKE = "8deaeef1f74ac8eed99aa74fc75346a581cb70f9d36dbe18e71c3c20b3cd68c2"
OUTER = {
    "BUILD.txt": (323, "4d09c61da08e18626c8d9c6e67c366114c12acb71f6e7772dfce4d61fb713d01"),
    "default/ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc.zip": (4000419, "4c0506e3e945d84d1adb2cb9897a6ea12e51d63dcd0528954d10a0f1469bc95c"),
    "default/ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc.zip.sha256": (116, "a7e55b6cd7b56cd4704b7cacec9c03c0372edcbba50ecd2f7cb645b786f8375e"),
    "slim/ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc-slim.zip": (3628706, "b01b6a48bca4632e4a4b2ed2b0bbb710a3be24afbe55911aff8c4bb2bef1c5c4"),
    "slim/ToyBoxes-0.1.0-alpha.1-x86_64-pc-windows-msvc-slim.zip.sha256": (121, "3d045253f49af0cb2c0ba64b6fabada6bfabfa394c1d151a4fc8140c979e4ee3"),
}
PACKAGE = (330, "dd564cddb0580f61224a7b573d9137e4bfa436fad87029309bd38fa29b02c171")
PE = (2045440, "16c7be0a05452c732b0439819c59563178cea0a902a30356ca53f34e8459efe6")
RECIPES = {
    "freezer-compare.py": (1055, "cdbdbc615918275aca184ba4c86741fb680c4414d414bbaa2f221a6db47e6065"),
    "freezer-compare.toybox": (182, "3a7018f2312bf5201a3e2d361d8169e2c59afb11830447ce9ffbd04a72d35965"),
}
GOLDEN = (
    '{"samples":6,"changed":1,"crossed_warm":1,"sum_delta_tenths":12,'
    '"max_abs_delta_tenths":12}\n'
)
MARKER = "WINDOWS_PAIRED_FREEZER_PROOF "


def require(value):
    if not value:
        raise ValueError("verification failed")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(data):
    return len(data), digest(data)


def file_bytes(path, cap):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_size <= cap)
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    require(len(data) == info.st_size)
    return data


def pinned_text(path, cap, expected):
    data = file_bytes(path, cap)
    require(digest(data) == expected)
    return data



def write_new(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def verify_archive(wrapper, scratch):
    """Verify and unpack the exact archive into an already-owned fresh directory."""
    from io import BytesIO

    image = file_bytes(wrapper, WRAPPER[0])
    require(fingerprint(image) == WRAPPER)
    helper = scratch / "smoke-package.py"
    write_new(helper, pinned_text(SOURCE / "scripts" / helper.name, 128 << 10, PINNED_SMOKE))
    tools = runpy.run_path(str(helper), run_name="_pinned_smoke")
    archive = scratch / (STEM + ".zip")
    with zipfile.ZipFile(BytesIO(image)) as outer:
        members = outer.infolist()
        require(len(members) == len(OUTER) and {m.orig_filename for m in members} == OUTER.keys())
        for member in members:
            expected = OUTER[member.orig_filename]
            require(
                member.file_size == expected[0]
                and stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG)
                and not member.is_dir() and not member.flag_bits & 1
            )
            with outer.open(member) as source:
                data = source.read(expected[0] + 1)
            require(fingerprint(data) == expected)
            if member.filename in {f"default/{archive.name}", f"default/{archive.name}.sha256"}:
                write_new(scratch / Path(member.filename).name, data)
    require(tools["check_sidecar"](archive) == OUTER[f"default/{archive.name}"][1])
    with zipfile.ZipFile(archive) as bundle:
        members = tools["validate_members"](bundle, STEM)
        require(len(members) == 89 and all(not m.is_dir() for m in members))
        require(all(f"{STEM}/examples/python/{name}" not in bundle.namelist() for name in RECIPES))
    root = tools["extract"](archive, scratch)
    require(fingerprint(file_bytes(root / "PACKAGE.json", PACKAGE[0])) == PACKAGE)
    metadata, executable = tools["inspect_package"](root, "default")
    require(metadata["target"] == "x86_64-pc-windows-msvc")
    require(tools["inspect_freezer"](root, metadata))
    pe = file_bytes(executable, PE[0])
    require(fingerprint(pe) == PE and pe[:2] == b"MZ")
    offset, = struct.unpack_from("<I", pe, 0x3C)
    require(0x40 <= offset <= len(pe) - 26)
    require(pe[offset:offset + 6] == b"PE\0\0\x64\x86" and pe[offset + 24:offset + 26] == b"\x0b\x02")
    return root, executable


def snapshot(root):
    entries = sorted(root.rglob("*"))
    require(len(entries) <= 160)
    result = {}
    for path in entries:
        info = path.lstat()
        require(not getattr(info, "st_file_attributes", 0) & 1024)
        key = str(path.relative_to(root))
        if stat.S_ISDIR(info.st_mode):
            result[key] = (info.st_mode, info.st_mtime_ns)
        else:
            result[key] = (info.st_mode, info.st_mtime_ns, fingerprint(file_bytes(path, 8 << 20)))
    return result


def emit(phase, **fields):
    print(MARKER + json.dumps({"phase": phase, **fields}, separators=(",", ":")), flush=True)


def run(wrapper):
    phase = "preflight"
    fuel = None
    try:
        require(sys.platform == "win32" and platform.machine().lower() in {"amd64", "x86_64"})
        base = Path(os.environ["RUNNER_TEMP"])
        info = base.lstat()
        require(
            base.is_absolute() and len(base.drive) == 2 and base.drive[1] == ":"
            and stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024
        )
        with tempfile.TemporaryDirectory(prefix="toyboxes-paired-", dir=base) as owned:
            scratch = Path(owned)
            root, exe = verify_archive(wrapper, scratch)
            work = scratch / "work"
            work.mkdir()
            for name, (length, expected) in RECIPES.items():
                data = pinned_text(SOURCE / "examples" / "python" / name, length, expected)
                require(len(data) == length)
                write_new(work / name, data)
            package_before, work_before = snapshot(root), snapshot(work)
            home = work / "absent-pool"
            env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
            env.update(PATH="", TEMP=str(scratch), TMP=str(scratch), TOYBOXES_HOME=str(home))
            samples = root / "examples" / "python"
            phase = "prelaunch"
            emit(phase, wrapper_sha256=WRAPPER[1], pe_sha256=PE[1])
            phase = "result"
            child = subprocess.run(
                [str(exe), "run", "freezer-compare.toybox",
                 "--input-file", str(samples / "freezer-a.bin"),
                 "--aux-input-file", str(samples / "freezer-b.bin"), "--json"],
                cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                timeout=30, shell=False, check=False,
            )
            emit(
                "observed", status=child.returncode,
                stdout_bytes=len(child.stdout), stderr_bytes=len(child.stderr),
            )
            require(child.returncode == 0 and not child.stderr and len(child.stdout) <= 4096)
            envelope = json.loads(child.stdout)
            require(type(envelope) is dict and set(envelope) == {"ok", "data"} and envelope["ok"] is True)
            reports = envelope["data"]
            require(type(reports) is list and len(reports) == 1)
            report = reports[0]
            require(
                type(report) is dict and set(report) == {"name", "fuel_used", "logs", "error"}
                and report["name"] == "freezer-compare" and report["error"] is None
                and report["logs"] == GOLDEN and type(report["fuel_used"]) is int
                and 1 <= report["fuel_used"] <= 100_000_000
            )
            fuel = report["fuel_used"]
            require(not os.path.lexists(home) and snapshot(root) == package_before and snapshot(work) == work_before)
            emit(phase, passed=True, fuel=fuel, logs_sha256=digest(GOLDEN.encode("ascii")))
            phase = "cleanup"
        require(not os.path.lexists(scratch))
        emit("cleaned", calls=1, passed=True, fuel=fuel)
        return 0
    except (KeyError, OSError, ValueError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError):
        emit(phase, passed=False)
        return 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wrapper", required=True, type=Path)
    return run(parser.parse_args().wrapper)


if __name__ == "__main__":
    raise SystemExit(main())
