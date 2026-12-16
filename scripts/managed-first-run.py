#!/usr/bin/env python3
"""Walk through a managed batch in a disposable pool. Python 3.11+, stdlib only.

Use only an independently verified, trusted, extracted native ToyBoxes
package. PACKAGE.json identifies the expected binary but does not prove its
authenticity. This tutorial does not download or extract anything.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile


TARGETS = {
    "x86_64-unknown-linux-gnu": ("Linux", ("x86_64", "amd64"), "toyboxes"),
    "x86_64-unknown-linux-musl": ("Linux", ("x86_64", "amd64"), "toyboxes"),
    "aarch64-apple-darwin": ("Darwin", ("arm64", "aarch64"), "toyboxes"),
    "x86_64-pc-windows-msvc": ("Windows", ("x86_64", "amd64"), "toyboxes.exe"),
}
SAMPLES = {
    "hello.wasm": (107, "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5"),
    "hello.toybox": (157, "b704703a1558a951cf6cee8d2f7cc362d21ab684afc7cf8cb7ae0b52554dda1b"),
    "receipt.wasm": (276, "23fdc1bc97843caf42b86b9cd3ee9c26afbfc4168d99ff86a4acaa5d22a1b042"),
    "receipt.toybox": (124, "ac581313d92e5e14ee215af821a5646d8e789bdc069d738d51ea3ddff22e91cb"),
}
# The authenticated Windows package contains CRLF manifest checkout bytes.
WINDOWS_MANIFESTS = {
    "hello.toybox": (166, "4620b90fb48d9ff16098d9661e0c5d0950d55337f46d4fda53f4f91228d1db3e"),
    "receipt.toybox": (132, "d08e0d09e92813619f775f7ddc8f99fc6afc740723f95f7c3679a629e5411a26"),
}
CAPACITY = {"memory": 128 << 20, "storage": 64 << 10, "cpu": 500}
ZERO = {"memory": 0, "storage": 0, "cpu": 0}
LIMITS = {
    "hello": {"memory": 8 << 20, "storage": 32 << 10, "cpu": 125},
    "receipt": {"memory": 64 << 20, "storage": 4 << 10, "cpu": 250},
}
OUTPUTS = {"hello": (70, "Hello, ToyBoxes!\n"), "receipt": (327, "batch-042")}
NAMES = tuple(OUTPUTS)
TIMEOUT = 10
MAX_JSON = 256 << 10


class WalkthroughError(Exception):
    """An operator-facing message that never includes paths or raw tool output."""


def require(condition, reason):
    if not condition:
        raise WalkthroughError(reason)


def not_reparse(info):
    attributes = getattr(info, "st_file_attributes", 0)
    return not attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)


def directory(path, reason):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and not_reparse(info), reason)


def read_regular(path, limit, reason):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and not_reparse(info)
            and 0 < info.st_size <= limit, reason)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) == info.st_size, reason)
    return data


def object_from_json(data, reason):
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise WalkthroughError(reason) from None
    require(isinstance(value, dict), reason)
    return value


def inspect_package(package):
    directory(package, "Use the extracted inner directory with PACKAGE.json.")
    metadata = object_from_json(
        read_regular(package / "PACKAGE.json", 16 << 10, "Invalid PACKAGE.json size or type."),
        "Invalid PACKAGE.json.",
    )
    version, variant, target = (metadata.get(key) for key in ("version", "variant", "target"))
    require(type(metadata.get("schema_version")) is int and metadata["schema_version"] == 1
            and metadata.get("package") == "ToyBoxes"
            and isinstance(version, str)
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-z0-9.+-]+)?", version)
            and variant in ("default", "slim")
            and isinstance(target, str) and target in TARGETS
            and (target != "x86_64-unknown-linux-musl" or variant == "slim"),
            "Unrecognized package metadata.")
    system, machines, filename = TARGETS[target]
    require(platform.system() == system and platform.machine().lower() in machines,
            "Choose a native package for this OS and architecture.")
    require(metadata.get("binary") == f"bin/{filename}", "Unexpected package binary path.")
    directory(package / "bin", "Expected a real bin directory.")
    directory(package / "examples", "Expected a real examples directory.")
    executable = package / "bin" / filename
    binary = read_regular(executable, 16 << 20, "Unexpected executable size or type.")
    require(sha256(binary).hexdigest() == metadata.get("binary_sha256"),
            "Executable checksum does not match PACKAGE.json.")

    return executable, read_shipped_samples(package, target)


def read_shipped_samples(package, target):
    samples = {}
    for name, pin in SAMPLES.items():
        options = [pin]
        if target == "x86_64-pc-windows-msvc" and name in WINDOWS_MANIFESTS:
            options.append(WINDOWS_MANIFESTS[name])
        limit = max(size for size, _ in options)
        data = read_regular(package / "examples" / name, limit, "Missing or changed shipped example.")
        require((len(data), sha256(data).hexdigest()) in options,
                "The shipped hello/receipt examples do not match this tutorial.")
        samples[name] = data
    return samples


def child_environment(work):
    empty = work / "empty-path"
    empty.mkdir()
    env = {
        "LC_ALL": "C",
        "PATH": str(empty),
        "HOME": str(work),
        "TMPDIR": str(work),
        "TMP": str(work),
        "TEMP": str(work),
        "TOYBOXES_HOME": str(work / "pool"),
    }
    # Windows may need its system directory to launch an otherwise isolated child.
    if os.name == "nt" and (system_root := os.environ.get("SystemRoot")):
        env["SystemRoot"] = system_root
    return env


def walkthrough(executable, samples, work):
    env = child_environment(work)
    for name, data in samples.items():
        with (work / name).open("xb") as stream:
            stream.write(data)

    def command(*args):
        op = args[0]
        try:
            result = subprocess.run(
                [str(executable), *args, "--json"],
                cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                timeout=TIMEOUT, check=False,
            )
        except subprocess.TimeoutExpired:
            raise WalkthroughError(f"{op} did not finish within {TIMEOUT} seconds.") from None
        except OSError:
            raise WalkthroughError("Could not launch the packaged native executable.") from None
        require(not result.stderr and 0 < len(result.stdout) <= MAX_JSON,
                f"{op} did not produce the expected JSON response.")
        return result.returncode, object_from_json(result.stdout, f"{op} returned invalid JSON.")

    def success(*args):
        status, payload = command(*args)
        require(status == 0 and payload.get("ok") is True and payload.get("error") is None
                and "data" in payload, f"{args[0]} did not succeed.")
        return payload["data"]

    def idle():
        require(success("stats") == {"capacity": CAPACITY, "used": ZERO, "running": 0},
                "Expected an idle pool with all reservations released.")

    def by_name(rows, reason):
        require(isinstance(rows, list) and len(rows) == len(NAMES)
                and all(isinstance(row, dict) and row.get("name") in NAMES for row in rows),
                reason)
        indexed = {row["name"]: row for row in rows}
        require(set(indexed) == set(NAMES), reason)
        return indexed

    def settled(state, error=None):
        rows = by_name(success("list"), "Expected exactly hello and receipt in list.")
        for name in NAMES:
            fuel, log = OUTPUTS[name] if state == "succeeded" else (0, "")
            row = rows[name]
            require(row.get("state") == state and row.get("runtime") == "wasm"
                    and row.get("limits") == LIMITS[name] and row.get("fuel_used") == fuel
                    and row.get("error") == error,
                    f"{name} did not reach the expected {state} state.")
            require(success("logs", name) == log, f"{name} has unexpected stored logs.")
        idle()

    def successful_batch():
        reports = by_name(success("start", *NAMES), "Expected two batch reports.")
        for name, (fuel, log) in OUTPUTS.items():
            require(reports[name] == {"name": name, "fuel_used": fuel, "logs": log, "error": None},
                    f"{name} did not return the expected log and fuel.")
        settled("succeeded")

    require(success("init", "--memory", "128MiB", "--storage", "64KiB", "--cpu", "0.5core")
            == CAPACITY, "Unexpected pool capacity.")
    for name in NAMES:
        require(success("create", f"{name}.toybox") == {"action": "created", "name": name},
                f"{name} was not registered.")
    successful_batch()
    print("Initial batch: hello 70 fuel; receipt 327 fuel. Pool idle.")

    # Only move the disposable sample already verified above, while the pool is idle.
    entry, held = work / "receipt.wasm", work / "receipt.held"
    entry.rename(held)
    try:
        status, payload = command("start", *NAMES)
        error = payload.get("error")
        prefix = "batch not started: could not prepare sandbox 'receipt': "
        require(status == 1 and payload.get("ok") is False and "data" not in payload
                and isinstance(error, dict) and error.get("code") == "E_IO"
                and isinstance(error.get("message"), str)
                and error["message"].startswith(prefix) and len(error["message"]) > len(prefix),
                "Expected E_IO naming receipt before execution. Use a current verified package.")
        settled("failed", error)
        print("Missing receipt: E_IO names receipt; neither guest ran. Logs cleared; pool idle.")
    finally:
        held.rename(entry)

    require(read_regular(entry, len(samples["receipt.wasm"]), "Invalid restored sample.")
            == samples["receipt.wasm"], "Restored receipt bytes differ.")
    successful_batch()
    print("One explicit retry: both original results restored. Pool idle.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path, metavar="PATH",
                        help="trusted extracted inner directory containing PACKAGE.json")
    args = parser.parse_args()
    try:
        executable, samples = inspect_package(args.package.absolute())
        with tempfile.TemporaryDirectory(prefix="toyboxes-managed-first-run-") as temp:
            walkthrough(executable, samples, Path(temp).resolve())
    except WalkthroughError as error:
        parser.exit(1, f"Managed walkthrough: {error}\n")
    except OSError:
        parser.exit(1, "Managed walkthrough: could not read the package or use private scratch.\n")
    print("Private walkthrough files removed.")


if __name__ == "__main__":
    main()
