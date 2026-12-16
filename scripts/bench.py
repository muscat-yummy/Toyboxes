"""Small end-to-end CLI sample. Python 3.9+; no Python packages required."""
import argparse
import json
import math
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "target" / "release" / ("toyboxes.exe" if os.name == "nt" else "toyboxes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--guest", type=Path, default=ROOT / "examples/hello.wasm")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--memory", help="guest memory envelope, e.g. 32MiB")
    parser.add_argument("--as-mib", type=int, help="Linux only: optional child address-space ceiling, in MiB")
    opts = parser.parse_args()
    if opts.count < 1:
        parser.error("count must be positive")
    binary = opts.binary.resolve(strict=True)
    guest = opts.guest.resolve(strict=True)
    cmd = [str(binary), "run", str(guest), "--json"]
    if opts.memory:
        cmd += ["--memory", opts.memory]
    if opts.as_mib is not None:
        if sys.platform != "linux" or opts.as_mib < 1 or not shutil.which("prlimit"):
            parser.error("--as-mib requires Linux, prlimit and a positive MiB count")
        # Only the harness applies the limit. Nothing in the runtime requires prlimit.
        cmd = ["prlimit", f"--as={opts.as_mib * 1024 * 1024}", "--", *cmd]

    elapsed = []
    if sys.platform == "linux":
        import resource
        start_usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    with tempfile.TemporaryDirectory() as scratch:
        env = dict(os.environ, TOYBOXES_HOME=str(Path(scratch) / "home"))
        env.pop("TOYBOXES_PYTHON", None)
        for _ in range(opts.count):
            start = time.perf_counter_ns()
            run = subprocess.run(cmd, cwd=scratch, env=env, capture_output=True, timeout=20)
            elapsed.append((time.perf_counter_ns() - start) / 1e6)
            if run.returncode or not json.loads(run.stdout)["ok"]:
                sys.exit(f"guest failed ({run.returncode}): {run.stdout!r} {run.stderr!r}")
    result = {
        "system": f"{platform.system()} {platform.machine()}",
        "guest": guest.name,
        "cli_bytes": binary.stat().st_size,
        "address_space_limit_mib": opts.as_mib,
        "memory": opts.memory or "guest default",
        "n": opts.count,
        "first_ms": round(elapsed[0], 3),
        "median_ms": round(statistics.median(elapsed), 3),
        "p95_ms": round(sorted(elapsed)[math.ceil(len(elapsed) * 0.95) - 1], 3),
    }
    if sys.platform == "linux":
        # ru_maxrss can include the Python launcher's pre-exec footprint.
        # Use the separate small bench-rss parent for high-water measurements.
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu = (usage.ru_utime - start_usage.ru_utime) + (usage.ru_stime - start_usage.ru_stime)
        result["mean_child_cpu_ms"] = round(cpu * 1000 / opts.count, 3)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
