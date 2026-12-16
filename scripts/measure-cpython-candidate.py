"""Measure an operator-built, stock CPython WASI candidate; do not execute it."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CAP = 32 << 20
ALPHA_LIMIT = 2 << 20
NAMES = ("encodings", "json", "re")


def read_candidate(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError("expected a regular local Wasm artifact")
    with path.open("rb") as stream:
        data = stream.read(CAP + 1)
    if len(data) > CAP:
        raise ValueError("offline measurement input exceeds 32 MiB")
    if data[:8] != b"\0asm\1\0\0\0":
        raise ValueError("expected a core WebAssembly version 1 module")
    return data


def tree_size(path):
    if not path.is_dir():
        raise ValueError(f"missing source directory {path.name}")
    total, count = 0, 0
    for file in path.rglob("*.py"):
        if file.is_file() and not file.is_symlink():
            total += file.stat().st_size
            count += 1
    return {"python_files": count, "source_bytes": total}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--inspector", required=True, type=Path)
    parser.add_argument("--alpha-cli", required=True, type=Path,
                        help="trusted verified ToyBoxes 0.1.0-alpha.1 CLI")
    parser.add_argument("--source", required=True, type=Path,
                        help="pristine CPython source root from this build")
    args = parser.parse_args()

    data = read_candidate(args.candidate)
    inspector = args.inspector.resolve(strict=True)
    cli = args.alpha_cli.resolve(strict=True)
    lib = args.source.resolve(strict=True) / "Lib"
    library = {
        "all_python_source_in_Lib_including_tests": tree_size(lib),
        "selected_directories_not_a_transitive_closure": {
            name: tree_size(lib / name) for name in NAMES
        },
    }

    with tempfile.TemporaryDirectory(prefix="toyboxes-cpython-measure-") as scratch:
        root = Path(scratch).resolve()
        module = root / "stock.wasm"
        module.write_bytes(data)
        env = os.environ.copy()
        env.pop("TOYBOXES_PYTHON", None)
        env["TOYBOXES_HOME"] = str(root / "uninitialized")
        inspection = subprocess.run(
            [str(inspector), str(module)], cwd=root, env=env, check=True,
            stdout=subprocess.PIPE, text=True, encoding="utf-8", timeout=30,
        )
        response = json.loads(inspection.stdout)
        if not isinstance(response, dict) or response.get("module_bytes") != len(data):
            raise ValueError("unexpected inspector response for copied candidate")
        if len(data) > ALPHA_LIMIT:
            # Exercise only the documented pre-execution input cap, with the
            # copied trusted release artifact and the frozen alpha binary.
            # Never attempt a direct WASI run or bypass the cap.
            source = root / "sample.py"
            source.write_text("print('boot')\n", encoding="utf-8")
            env["TOYBOXES_PYTHON"] = str(module)
            env["PATH"] = str(root / "empty-path")
            run = subprocess.run(
                [str(cli), "run", str(source), "--memory", "64MiB", "--json"],
                cwd=root, env=env, capture_output=True, timeout=10,
            )
            result = json.loads(run.stdout)
            if (run.returncode != 1 or result.get("ok") is not False
                    or result.get("error", {}).get("code") != "E_SIZE"
                    or "data" in result or run.stderr
                    or Path(env["TOYBOXES_HOME"]).exists()):
                raise ValueError("expected documented refusal before a guest report")
            refusal = {"checked": True, "code": "E_SIZE", "guest_report": False}
        else:
            refusal = {"checked": False, "reason": "input fits original loader cap; no run attempted"}
    print(json.dumps({
        "candidate_bytes": len(data),
        "candidate_sha256": hashlib.sha256(data).hexdigest(),
        "alpha_input_cap_bytes": ALPHA_LIMIT,
        "alpha_cli_pre_execution_refusal": refusal,
        "inspector": response,
        "source_library_inventory": library,
    }, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"measurement failed: {error}")
