#!/usr/bin/env python3
"""Independently verify the sealed Windows file-input review ZIP, then run two owned examples."""
import argparse
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

# Bound to one sealed review archive before publishing or running.
PINS = {
    "root": "ToyBoxes-Python-file-input-review-0019763-windows-x64",
    "archive": {"bytes":3897138,"sha256":"1f8dc7b1619f6c16fc50df4755b5f85c6a652fa4e3736e562f04cd9128cf5f13"},
    "sidecar": {"bytes":124,"sha256":"a5ed09107cd4bfe7ba454bb2c6c98db582aa3886cf58693036c1fe7373fe206f"},
    "members": 89,
    "producer": {"commit":"0019763fb89192fed2cc75296c9ddfcbdd49474b","run":50200709302,
                 "job":154822160360,"artifact":17183648145,
                 "wrapper_sha256":"e199c6f10d439a63192ef0e5979c9512cdc062d9b0a0da2d46d97c6270513f26",
                 "canonical_sha256":"d096597b38061e00cf2c119b11628a21da6b6ea9573e7e6853c434c07b545780"},
    "files": {
        "FIRST-RUN.ja.md": {"bytes":4284,"sha256":"9864f81fcf5dc2f2b16c0c9bd738d814d7c1fb906b0d5fd1ab1c654a97e746e3"},
        "REVIEW.json": {"bytes":1933,"sha256":"524de3dc44412f1ef3cb226dd2dc5490c914806d9d76f48cc6c5c0a2689ba525"},
        "bin/toyboxes.exe": {"bytes":1983488,"sha256":"39fd19b3b2147f79b26afab7380461c6b02b6e7b77deabfef8c866bcc1c4e546"},
        "examples/python/freezer-summary.py": {"bytes":734,"sha256":"f8103b47d932851dbf6031eb4cd51fdfa45acf6d801fb5f147b4d371228ca6cf"},
        "examples/python/freezer-summary.toybox": {"bytes":182,"sha256":"1add4aefec6e8217e5bc7a00014e95295f5d41a3391374bacb9e18a7c68dff7b"},
        "examples/python/freezer-a.bin": {"bytes":12,"sha256":"5122a3ed620e7fd953abcd1b692be8694fffd90971d649c96411ceab32f79b4b"},
        "examples/python/freezer-b.bin": {"bytes":12,"sha256":"c6c2353a9d498092e9d482b07eb14d256c09249980731b7ba1d51feaaaa85a7f"},
    },
    "fuel":{"a":21635746,"b":21662217},
}
CAP = 4096
MAX_ARCHIVE = 8 << 20
MAX_MEMBERS = 128
MAX_UNCOMPRESSED = 8 << 20
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
CASES = (
    ("a", "38ff3dff51ff60ff4bff4aff", 2, -1093),
    ("b", "38ff3dff51ff60ff4bff56ff", 3, -1081),
)


def need(valid, code):
    if not valid:
        raise ValueError(code)


def identity(blob):
    return {"bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}


def compact(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def append(journal, obj):
    journal.write(compact(obj) + b"\n")
    journal.flush()
    os.fsync(journal.fileno())


def ordinary(path, expected):
    meta = path.lstat()
    need(expected(meta.st_mode) and not getattr(meta, "st_file_attributes", 0) & REPARSE,
         "nonregular_or_reparse")
    return meta


def read(path, cap):
    need(ordinary(path, stat.S_ISREG).st_size <= cap, "file_cap")
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    need(len(data) <= cap, "read_cap")
    return data


def native_windows_x64():
    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get = kernel.GetCurrentProcess
    get.argtypes = []
    get.restype = wintypes.HANDLE
    query = kernel.IsWow64Process2
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.USHORT)]
    query.restype = wintypes.BOOL
    process, native = wintypes.USHORT(), wintypes.USHORT()
    return bool(query(get(), ctypes.byref(process), ctypes.byref(native))
                and process.value == 0 and native.value == 0x8664)


def package_files(archive, pins):
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        infos = package.infolist()
        need(len(infos) == pins["members"] <= MAX_MEMBERS
             and sum(item.file_size for item in infos) <= MAX_UNCOMPRESSED, "member_bounds")
        keys = set()
        names = []
        regular = {}
        for info in infos:
            parts = info.filename.split("/")
            need(len(parts) >= 2 and parts[0] == pins["root"], "member_root")
            need(all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) and part not in (".", "..")
                     and not part.endswith(".")
                     and not re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", part.split(".")[0], re.I)
                     for part in parts),
                 "member_name")
            name = "/".join(parts[1:])
            key = name.casefold()
            need(key not in keys and stat.S_ISREG(info.external_attr >> 16)
                 and not info.external_attr & 0x410 and not info.flag_bits & 1,
                 "member_kind_or_duplicate")
            keys.add(key)
            names.append((name, info))
        for name, info in names:
            parents = PureWindowsPath(name).parents
            need(not any(str(p).replace("\\", "/").casefold() in keys for p in parents),
                 "member_prefix_conflict")
            with package.open(info) as member:
                payload = member.read(info.file_size + 1)
            need(len(payload) == info.file_size, "member_length")
            regular[name] = payload
    for name, expected in pins["files"].items():
        need(identity(regular[name]) == expected, "selected_member_identity")
    return regular


def snapshot(folder):
    rows = {}
    pending = [folder]
    while pending:
        parent = pending.pop()
        for path in parent.iterdir():
            need(len(rows) < 4 * MAX_MEMBERS, "snapshot_cap")
            st = ordinary(path, lambda mode: stat.S_ISREG(mode) or stat.S_ISDIR(mode))
            key = path.relative_to(folder).as_posix()
            if stat.S_ISDIR(st.st_mode):
                rows[key] = (st.st_mode, st.st_mtime_ns, None)
                pending.append(path)
            else:
                rows[key] = (st.st_mode, st.st_mtime_ns, identity(read(path, MAX_UNCOMPRESSED)))
    return rows


def capture(argv, cwd, env):
    buffers = [bytearray(), bytearray()]
    overflow = threading.Event()
    broken = threading.Event()

    def reader(index, pipe):
        try:
            while piece := pipe.read1(min(1024, CAP + 1 - len(buffers[index]))):
                buffers[index].extend(piece)
                if len(buffers[index]) > CAP:
                    overflow.set()
                    return
        except OSError:
            broken.set()

    child = subprocess.Popen(argv, cwd=cwd, env=env, shell=False, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    threads = [threading.Thread(target=reader, args=(index, pipe), daemon=True)
               for index, pipe in enumerate((child.stdout, child.stderr))]
    for thread in threads:
        thread.start()
    end = time.monotonic() + 15
    while (child.poll() is None or any(t.is_alive() for t in threads)) and time.monotonic() < end:
        if overflow.is_set() or broken.is_set():
            break
        overflow.wait(.01)
    timed_out = time.monotonic() >= end
    if child.poll() is None:
        child.kill()
        child.wait(timeout=5)
        issue = "capture_limit" if overflow.is_set() else "capture_error" if broken.is_set() else "deadline"
    else:
        issue = "deadline" if timed_out else None
    for thread in threads:
        thread.join(timeout=.5)
    if not any(t.is_alive() for t in threads):
        child.stdout.close()
        child.stderr.close()
    else:
        issue = issue or "capture_incomplete"
    if overflow.is_set():
        issue = issue or "capture_limit"
    if broken.is_set():
        issue = issue or "capture_error"
    return child.returncode, bytes(buffers[0]), bytes(buffers[1]), issue


def oracle(case, binary_hex, warm, total):
    nums = struct.unpack("<6h", bytes.fromhex(binary_hex))
    need((sum(n > -180 for n in nums), sum(nums), min(nums), max(nums))
         == (warm, total, -200, -160), "independent_oracle")
    return compact(dict(samples=6, warm_samples=warm, min_tenths=-200, max_tenths=-160,
                        sum_tenths=total)).decode("ascii") + "\n"


def observation(code, stdout, stderr, issue, log, expected_fuel):
    row = None
    error = None
    try:
        value = json.loads(stdout)
        if isinstance(value, dict):
            rows = value.get("data")
            if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
                row = rows[0]
            candidate = value.get("error")
            if isinstance(candidate, dict):
                error = candidate.get("code")
    except (ValueError, RecursionError):
        pass
    fuel = row.get("fuel_used") if row else None
    bounded = type(fuel) is int and 1 <= fuel <= 100_000_000
    body = compact({"ok":True, "data":[dict(name="freezer-summary", fuel_used=fuel if bounded else None,
                                           logs=log, error=None)]})
    exact = stdout in (body + b"\n", body + b"\r\n")
    return {"status":code, "capture_issue":issue, "stdout":identity(stdout), "stderr":identity(stderr),
            "error_code":error if isinstance(error, str) and error in
            {"E_CONFIG","E_FUEL","E_IO","E_MEMORY","E_PYTHON_RUNTIME","E_SIZE","E_STATE","E_TRAP","E_USAGE"} else None,
            "fuel":fuel if bounded else None, "exact_output":exact,
            "pass":issue is None and code == 0 and not stderr and exact and bounded and
            (expected_fuel is None or fuel == expected_fuel)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", required=True, type=Path)
    cli.add_argument("--sidecar", required=True, type=Path)
    cli.add_argument("--receipt", required=True, type=Path)
    args = cli.parse_args()
    need(PINS is not None and native_windows_x64(), "exact_native_windows_x64_required")
    archive = read(args.archive, MAX_ARCHIVE)
    sidecar = read(args.sidecar, 512)
    need(identity(archive) == PINS["archive"] and identity(sidecar) == PINS["sidecar"], "archive_identity")
    need(args.archive.name == PINS["root"] + ".zip"
         and sidecar == (PINS["archive"]["sha256"] + "  " + args.archive.name + "\n").encode("ascii"),
         "sidecar_format")
    files = package_files(archive, PINS)
    pe = files["bin/toyboxes.exe"]
    pe_start = int.from_bytes(pe[0x3c:0x40], "little")
    need(pe[:2] == b"MZ" and 0x40 <= pe_start <= len(pe) - 26
         and pe[pe_start:pe_start + 6] == b"PE\0\0\x64\x86"
         and pe[pe_start + 24:pe_start + 26] == b"\x0b\x02", "not_native_pe32_plus_amd64")
    package_dir = "package"
    manifest = Path("examples/python/freezer-summary.toybox")
    runtime_env = {"PATH": "", "SystemRoot": os.environ["SystemRoot"],
                   "WINDIR": os.environ.get("WINDIR", os.environ["SystemRoot"])}
    receipt = args.receipt.absolute()
    outcomes = []
    with receipt.open("xb") as journal:
        append(journal, {"phase":"verified", "archive":PINS["archive"], "sidecar":PINS["sidecar"],
                         "members":len(files), "producer":PINS["producer"], "selected":PINS["files"]})
        with tempfile.TemporaryDirectory(prefix="tb input ", dir=receipt.parent) as scratch:
            scratch = Path(scratch).absolute()
            package = scratch / package_dir
            package.mkdir()
            for name, blob in files.items():
                path = package / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as out:
                    out.write(blob)
            before = snapshot(scratch)
            home = scratch / "absent pool"
            env = {**runtime_env, "TOYBOXES_HOME":str(home)}
            for case, binary_hex, warm, total in CASES:
                filename = f"examples/python/freezer-{case}.bin"
                need(files[filename] == bytes.fromhex(binary_hex), "owned_fixture")
                log = oracle(case, binary_hex, warm, total)
                append(journal, {"phase":"attempt", "case":case})
                try:
                    got = capture([package / "bin/toyboxes.exe", "run", package / manifest,
                                   "--input-file", package / filename, "--json"], package, env)
                except (OSError, subprocess.SubprocessError, ValueError):
                    append(journal, {"phase":"result", "case":case, "pass":False, "capture_issue":"launcher_or_capture"})
                    raise
                result = observation(*got, log, PINS["fuel"][case])
                try:
                    unchanged = snapshot(scratch) == before
                except (OSError, ValueError):
                    unchanged = False
                result.update(phase="result",case=case,unchanged_no_pool=unchanged)
                result["pass"] = result["pass"] and unchanged
                append(journal, result)
                need(result["pass"], "native_gate_failed")
                outcomes.append({"case":case,"logs":log,"fuel":result["fuel"],"stdout":result["stdout"]})
        need(not scratch.exists(), "scratch_cleanup")
        final = {"phase":"complete","pass":True,"producer":PINS["producer"],"archive":PINS["archive"],
                 "PE":PINS["files"]["bin/toyboxes.exe"],"outcomes":outcomes,"cleaned":True}
        append(journal, final)
    print("WINDOWS_FILE_INPUT_REVIEW_VERIFIED " + compact(final).decode("ascii"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError):
        sys.exit("Windows file-input witness failed; no verified result (see bounded receipt if present).")
