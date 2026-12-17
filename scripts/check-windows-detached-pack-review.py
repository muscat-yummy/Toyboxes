#!/usr/bin/env python3
"""Run only the pinned detached Pack 1 report on a native Windows x64 host."""

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time


PINS = {
    "toyboxes.exe": (1584640, "43ab3fd2e62cfc7b0d7f451a5caf00f3d3cba4adbcd261d2122078949551f9b4"),
    "pocketpy.wasm": (370569, "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"),
    "report.toybox": (148, "6709e1d946ed0c1ee87b11cb352e6525889573d60221b7c0826defba76ba61d9"),
    "main.py": (425, "177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5"),
}
FUEL = 15_560_953
LOG = "Above 34 : [37]\n"
EXPECTED = {"ok": True, "data": [{"name": "report", "fuel_used": FUEL, "logs": LOG, "error": None}]}
ERROR_CODES = frozenset({
    "E_CONFIG", "E_IO", "E_PYTHON_RUNTIME", "E_IMPORT", "E_SOURCE",
    "E_INSTANTIATE", "E_FUEL", "E_MEMORY", "E_TRAP", "E_POOL", "E_BUSY",
})
CAP = 4096
DEADLINE = 30
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def compact(record):
    return json.dumps(record, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def ordinary(path, predicate):
    meta = path.lstat()
    if not predicate(meta.st_mode) or getattr(meta, "st_file_attributes", 0) & REPARSE:
        raise ValueError("nonordinary path")
    return meta


def snapshot(root):
    ordinary(root, stat.S_ISDIR)
    if {file.name for file in root.iterdir()} != PINS.keys():
        raise ValueError("unexpected directory contents")
    result = {}
    for name, (size, expected_hash) in PINS.items():
        file = root / name
        metadata = ordinary(file, stat.S_ISREG)
        if metadata.st_size != size:
            raise ValueError("incorrect input size")
        with file.open("rb") as stream:
            data = stream.read(size + 1)
        if len(data) != size or digest(data) != expected_hash:
            raise ValueError("incorrect input digest")
        result[name] = (data, metadata.st_mtime_ns, metadata.st_mode)
    return result


def native_windows_x64():
    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    query = kernel.IsWow64Process2
    query.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.USHORT),
    ]
    query.restype = wintypes.BOOL
    process, native = wintypes.USHORT(), wintypes.USHORT()
    return bool(
        query(kernel.GetCurrentProcess(), ctypes.byref(process), ctypes.byref(native))
        and process.value == 0
        and native.value == 0x8664
    )


def child_env(work):
    root = Path(os.environ["SystemRoot"])
    windir = Path(os.environ.get("WINDIR", str(root)))
    if not root.is_absolute() or not windir.is_absolute() or root != windir:
        raise ValueError("inconsistent Windows system directory")
    return {
        "SystemRoot": str(root), "WINDIR": str(windir), "PATH": "",
        "TOYBOXES_HOME": str(work / "absent pool"),
        "TOYBOXES_PYTHON": str(work / "pocketpy.wasm"),
    }


def capture(work):
    """Bound both pipes while the child runs, then terminate only that child."""
    buffers = [bytearray(), bytearray()]
    faults = [None, None]
    wake = threading.Event()

    def reader(index, pipe):
        try:
            while chunk := pipe.read1(min(1024, CAP + 1 - len(buffers[index]))):
                buffers[index].extend(chunk)
                if len(buffers[index]) > CAP:
                    faults[index] = "capture_limit"
                    return
        except OSError:
            faults[index] = "capture_error"
        finally:
            wake.set()

    try:
        process = subprocess.Popen(
            [str(work / "toyboxes.exe"), "run", "report.toybox", "--json"],
            cwd=work, env=child_env(work), stdin=subprocess.DEVNULL, shell=False,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    except (OSError, ValueError, KeyError):
        return "launch_failure", None, b"", b""

    readers = [
        threading.Thread(target=reader, args=(i, pipe), daemon=True)
        for i, pipe in enumerate((process.stdout, process.stderr))
    ]
    for thread in readers:
        thread.start()
    until = time.monotonic() + DEADLINE
    issue = None
    while (process.poll() is None or any(thread.is_alive() for thread in readers)) and not any(faults):
        remaining = until - time.monotonic()
        if remaining <= 0:
            issue = "deadline"
            break
        wake.wait(min(0.05, remaining))
        wake.clear()
    issue = issue or next((fault for fault in faults if fault), None)
    if process.poll() is None:
        try:
            process.kill()
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            issue = "termination_unverified"
    for thread in readers:
        thread.join(timeout=1)
    if any(thread.is_alive() for thread in readers):
        issue = issue or "capture_incomplete"
    else:
        process.stdout.close()
        process.stderr.close()
    issue = issue or next((fault for fault in faults if fault), None)
    return issue, process.returncode, bytes(buffers[0]), bytes(buffers[1])


def classify(issue, status, stdout, stderr):
    payload = compact(EXPECTED)
    exact = stdout in (payload + b"\n", payload + b"\r\n")
    report = {}
    error = {}
    try:
        envelope = json.loads(stdout)
        if isinstance(envelope, dict):
            data = envelope.get("data")
            if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
                report = data[0]
            error = envelope.get("error")
            if not isinstance(error, dict):
                error = report.get("error")
    except (ValueError, RecursionError):
        pass
    code = error.get("code") if isinstance(error, dict) else None
    fuel = report.get("fuel_used")
    logs = report.get("logs")
    log_bytes = logs.encode("utf-8", "surrogatepass") if isinstance(logs, str) else None
    return {
        "type": "result",
        "status": status,
        "capture_issue": issue,
        "error_code": code if isinstance(code, str) and code in ERROR_CODES else None,
        "fuel_used": fuel if type(fuel) is int and 0 <= fuel <= 100_000_000 else None,
        "logs_sha256": digest(log_bytes) if log_bytes is not None else None,
        "stdout_bytes": len(stdout),
        "stdout_sha256": digest(stdout),
        "stderr_bytes": len(stderr),
        "stderr_sha256": digest(stderr),
        "exact_success_stdout": exact,
        "pass": issue is None and status == 0 and not stderr and exact,
    }


def append(journal, record):
    journal.write(compact(record) + b"\n")
    journal.flush()
    os.fsync(journal.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    if not native_windows_x64():
        raise ValueError("native Windows x64 required")
    inputs = args.input_dir.absolute()
    receipt = args.receipt.absolute()
    if receipt.resolve().is_relative_to(inputs.resolve()):
        raise ValueError("receipt must be outside verified directory")
    original = snapshot(inputs)
    hashes = {name: pin[1] for name, pin in PINS.items()}
    with (
        receipt.open("xb") as journal,
        tempfile.TemporaryDirectory(prefix="ToyBoxes review ", dir=receipt.parent) as scratch,
    ):
        work = Path(scratch).absolute()
        for name, (data, _, _) in original.items():
            with (work / name).open("xb") as file:
                file.write(data)
        before = snapshot(work)
        append(journal, {"type": "attempt", "input_sha256": hashes, "native_windows_x64": True})
        result = classify(*capture(work))
        try:
            unchanged = snapshot(work) == before and snapshot(inputs) == original
        except (OSError, ValueError):
            unchanged = False
        result.update({"input_sha256": hashes, "inputs_unchanged_no_host_outputs": unchanged})
        result["pass"] &= unchanged
        append(journal, result)
        if not result["pass"]:
            raise ValueError("native gate failed; see classified receipt")
    print(compact(result).decode("ascii"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError):
        print("Windows detached Pack 1 check failed; no verified result.", file=sys.stderr)
        sys.exit(1)
