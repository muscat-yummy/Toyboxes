"""Validate and run a trusted local ToyBoxes build ZIP. Python 3.11+, stdlib only."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

MAX_ARCHIVE = 32 << 20
MAX_ENTRY = 16 << 20
MAX_EXPANDED = 64 << 20
MAX_ENTRIES = 256
HEX = r"[0-9a-f]{64}"
PART = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{n}" for prefix in ("COM", "LPT") for n in range(1, 10)
}
MUSL_TARGET = "x86_64-unknown-linux-musl"
# Independent archive-byte checks for the pinned native build toolchain.
# The read-only ELF checks do not identify the source of any object code.
STATIC_NOTICE_SHA256 = {
    "toolchain/musl-1.2.5-COPYRIGHT.txt": "f9bc4423732350eb0b3f7ed7e91d530298476f8fec0c6c427a1c04ade22655af",
    "toolchain/llvm-compiler-rt-LICENSE.txt": "1a8f1058753f1ba890de984e48f0242a3a5c29a6a8f2ed9fd813f36985387e8d",
    "toolchain/llvm-libunwind-LICENSE.txt": "b5efebcaca80879234098e52d1725e6d9eb8fb96a19fce625d39184b705f7b6d",
    "toolchain/rust-compiler-builtins-LICENSE.txt": "ab6eec6caf0fa5775e411c7a8bc6a45c4ef2956b0980b157ab74fc5cd62a928b",
    "toolchain/Rust-COPYRIGHT-library.html": "626556344c12679d7cab2c1aa2ce80de01937b62c2c88c62f0650a469be18799",
    "toolchain/licenses/MIT.txt": "b85dcd3e453d05982552c52b5fc9e0bdd6d23c6f8e844b984a88af32570b0cc0",
    "toolchain/licenses/Apache-2.0.txt": "074e6e32c86a4c0ef8b3ed25b721ca23aca83df277cd88106ef7177c354615ff",
    "toolchain/licenses/LLVM-exception.txt": "e34c58338bd89d43e709e226610d8f32b3e3c47f4ad9a99a8dc1d4ac7842488e",
}
TARGETS = {
    MUSL_TARGET: ("Linux", {"x86_64", "amd64"}, "bin/toyboxes"),
    "x86_64-unknown-linux-gnu": ("Linux", {"x86_64", "amd64"}, "bin/toyboxes"),
    "aarch64-apple-darwin": ("Darwin", {"arm64", "aarch64"}, "bin/toyboxes"),
    "x86_64-pc-windows-msvc": ("Windows", {"amd64", "x86_64"}, "bin/toyboxes.exe"),
}
REQUIRED = (
    "PACKAGE.json", "LICENSE", "THIRD_PARTY.md", "THIRD_PARTY_NOTICES.txt",
    "SECURITY.md", "README.md",
    "docs/install.md", "examples/hello.wasm", "examples/hello.toybox",
    "examples/receipt.wasm", "examples/receipt.toybox",
    "examples/python/main.py", "examples/python/report.toybox",
    "examples/python/csv_report.py", "examples/python/csv-report.toybox",
    "runtimes/python/licenses/PocketPy.txt", "toolchain/Rust-COPYRIGHT-library.html",
    "toolchain/licenses/MIT.txt", "toolchain/licenses/Apache-2.0.txt",
    "toolchain/licenses/LLVM-exception.txt",
)


def need(test, reason):
    if not test:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as fh:
        return file_digest(fh, "sha256").hexdigest()


def check_sidecar(path):
    need(path.suffix == ".zip" and path.is_file() and not path.is_symlink(),
         "expected a regular package ZIP")
    need(0 < path.stat().st_size <= MAX_ARCHIVE, "package ZIP exceeds the archive size bound")
    sidecar = path.with_suffix(".zip.sha256")
    need(sidecar.is_file() and not sidecar.is_symlink() and sidecar.stat().st_size <= 512,
         "missing or oversized SHA-256 sidecar")
    m = re.fullmatch(f"({HEX})  {re.escape(path.name)}\n?", sidecar.read_text(encoding="ascii"))
    need(m is not None, "SHA-256 sidecar must name exactly this ZIP")
    need(sha(path) == m[1], "package ZIP SHA-256 mismatch")
    return m[1]


def validate_members(archive, stem):
    members = archive.infolist()
    need(0 < len(members) <= MAX_ENTRIES, "unexpected number of ZIP entries")
    total = 0
    seen = {}
    for info in members:
        raw = info.orig_filename
        part = raw.removesuffix("/").split("/")
        needs_filesystem = info.is_dir() or len(part) > 1
        need(needs_filesystem and part[0] == stem, "ZIP entry is not beneath the expected root")
        need(all(PART.fullmatch(p) and not p.endswith(".")
                 and p.split(".", 1)[0].upper() not in RESERVED for p in part),
             "ZIP entry has a nonportable path")
        need(len(part) <= 9 and len(raw) <= 218, "ZIP entry path exceeds package bounds")
        name = "/".join(part).lower()
        need(name not in seen, "duplicate or case-conflicting ZIP entries")
        kind = stat.S_IFMT(info.external_attr >> 16)
        need(kind in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG),
             "ZIP entry is not a regular file or directory")
        need(not (info.flag_bits & 1) and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
             "unexpected ZIP encryption or compression")
        need(0 <= info.file_size <= (0 if info.is_dir() else MAX_ENTRY),
             "ZIP entry exceeds the expanded size bound")
        total += info.file_size
        need(total <= MAX_EXPANDED, "ZIP exceeds the total expanded size bound")
        seen[name] = info
    for name in seen:
        parts = name.split("/")
        for i in range(1, len(parts)):
            parent = seen.get("/".join(parts[:i]))
            need(parent is None or parent.is_dir(), "a file is also used as a directory")
    return members


def extract(package, dest):
    # This destination comes from TemporaryDirectory, not archive entries.
    # Never call extractall or restore owner/group/mode from the archive.
    with zipfile.ZipFile(package) as archive:
        for info in validate_members(archive, package.stem):
            target = dest.joinpath(*info.filename.removesuffix("/").split("/"))
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            remaining = info.file_size
            with archive.open(info) as src, target.open("xb") as out:
                while block := src.read(min(remaining + 1, 65536)):
                    remaining -= len(block)
                    need(remaining >= 0, "ZIP length changed during extraction")
                    out.write(block)
            need(remaining == 0, "ZIP member had an inaccurate uncompressed length")
            if os.name != "nt" and (info.external_attr >> 16) & 0o111:
                target.chmod(0o700)
    return dest / package.stem


def verify_static_notices(root):
    for relative, digest in STATIC_NOTICE_SHA256.items():
        notice = root / relative
        need(notice.is_file() and sha(notice) == digest,
             f"missing or mismatched static toolchain notice: {relative}")


def inspect_package(root, variant):
    metadata_path = root / "PACKAGE.json"
    need(metadata_path.is_file() and metadata_path.stat().st_size <= 16 << 10,
         "missing or oversized PACKAGE.json")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    need(isinstance(metadata, dict) and metadata.get("schema_version") == 1
         and metadata.get("package") == "ToyBoxes" and metadata.get("variant") == variant,
         "wrong package metadata or binary variant")
    target = metadata.get("target")
    need(isinstance(target, str) and target in TARGETS, "unsupported package target")
    version = metadata.get("version")
    need(isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-z0-9.+-]+)?", version),
         "invalid package version")
    suffix = "" if variant == "default" else "-slim"
    need(root.name == f"ToyBoxes-{version}-{target}{suffix}", "package name and metadata differ")
    binary_path = TARGETS[target][2]
    need(metadata.get("binary") == binary_path, "wrong binary path in metadata")
    exe = root / binary_path
    need(exe.is_file() and 0 < exe.stat().st_size <= MAX_ENTRY, "binary missing or invalid")
    need(sha(exe) == metadata.get("binary_sha256"), "packaged binary SHA-256 mismatch")
    need(all((root / p).is_file() and (root / p).stat().st_size > 0 for p in REQUIRED),
         "package missing notices, guide or sample")
    if target == MUSL_TARGET:
        need(variant == "slim", "the static musl target is slim only")
        need(metadata.get("image") == {
            "format": "ELF64", "loader": None, "libc": "musl", "linkage": "static",
        }, "unexpected static image metadata")
        verify_static_notices(root)
    return metadata, exe


FREEZER_FILES = {
    "freezer-summary.py": (734, "f8103b47d932851dbf6031eb4cd51fdfa45acf6d801fb5f147b4d371228ca6cf"),
    "freezer-summary.toybox": (182, "1add4aefec6e8217e5bc7a00014e95295f5d41a3391374bacb9e18a7c68dff7b"),
    "freezer-a.bin": (12, "5122a3ed620e7fd953abcd1b692be8694fffd90971d649c96411ceab32f79b4b"),
    "freezer-b.bin": (12, "c6c2353a9d498092e9d482b07eb14d256c09249980731b7ba1d51feaaaa85a7f"),
}


def inspect_freezer(root, metadata):
    enabled = metadata["variant"] == "default" and metadata["target"] in (
        "x86_64-unknown-linux-gnu", "aarch64-apple-darwin", "x86_64-pc-windows-msvc",
    )
    for name, (length, digest) in FREEZER_FILES.items():
        path = root / "examples" / "python" / name
        if enabled:
            need(path.is_file() and path.stat().st_size == length and sha(path) == digest,
                 f"missing or incorrect freezer sample: {name}")
        else:
            need(not path.exists(), f"unexpected freezer sample: {name}")
    return enabled


def smoke_freezer(command, examples, pool):
    """Verify only the two trusted packaged Python input examples on an absent pool."""
    sample = examples / "python"

    def fingerprint():
        return {name: (path.read_bytes(), path.stat().st_mtime_ns)
                for name in FREEZER_FILES if (path := sample / name).is_file()}

    before = fingerprint()
    need(len(before) == len(FREEZER_FILES) and not os.path.lexists(pool),
         "freezer sample requires complete input and an absent pool")
    for case, warm, total, fuel in (("a", 2, -1093, 21635746), ("b", 3, -1081, 21662217)):
        logs = json.dumps({
            "samples": 6, "warm_samples": warm, "min_tenths": -200, "max_tenths": -160,
            "sum_tenths": total,
        }, separators=(",", ":")) + "\n"
        reports = command("run", sample / "freezer-summary.toybox",
                          "--input-file", sample / f"freezer-{case}.bin")
        need(reports == [{"name": "freezer-summary", "fuel_used": fuel, "logs": logs, "error": None}],
             f"unexpected freezer case {case} report")
        need(fingerprint() == before and not os.path.lexists(pool),
             "freezer run changed packaged input or created a pool")


FREEZER_PAIR_FILES = {
    "freezer-compare.py": (1055, "cdbdbc615918275aca184ba4c86741fb680c4414d414bbaa2f221a6db47e6065"),
    "freezer-compare.toybox": (182, "3a7018f2312bf5201a3e2d361d8169e2c59afb11830447ce9ffbd04a72d35965"),
}


def inspect_freezer_pair(root, metadata):
    enabled = metadata["variant"] == "default" and metadata["target"] in (
        "x86_64-unknown-linux-gnu", "aarch64-apple-darwin", "x86_64-pc-windows-msvc",
    )
    for name, (length, digest) in FREEZER_PAIR_FILES.items():
        path = root / "examples" / "python" / name
        if enabled:
            need(path.is_file() and path.stat().st_size == length and sha(path) == digest,
                 f"missing or incorrect paired freezer sample: {name}")
        else:
            need(not os.path.lexists(path), f"unexpected paired freezer sample: {name}")
    return enabled


def smoke_freezer_pair(command, examples, pool):
    """Verify the packaged A-to-B comparison without starting a pool."""
    sample = examples / "python"
    files = {**FREEZER_FILES, **FREEZER_PAIR_FILES}

    def fingerprint():
        return {name: (path.read_bytes(), path.stat().st_mtime_ns)
                for name in files if (path := sample / name).is_file()}

    before = fingerprint()
    need(len(before) == len(files) and not os.path.lexists(pool),
         "paired freezer sample requires complete input and an absent pool")
    reports = command("run", sample / "freezer-compare.toybox",
                      "--input-file", sample / "freezer-a.bin",
                      "--aux-input-file", sample / "freezer-b.bin")
    need(isinstance(reports, list) and len(reports) == 1 and isinstance(reports[0], dict),
         "unexpected paired freezer report shape")
    fuel = reports[0].get("fuel_used")
    logs = json.dumps({
        "samples": 6, "changed": 1, "crossed_warm": 1,
        "sum_delta_tenths": 12, "max_abs_delta_tenths": 12,
    }, separators=(",", ":")) + "\n"
    need(type(fuel) is int and 0 < fuel <= 100_000_000
         and reports == [{"name": "freezer-compare", "fuel_used": fuel, "logs": logs, "error": None}],
         "unexpected paired freezer report")
    need(fingerprint() == before and not os.path.lexists(pool),
         "paired freezer run changed packaged input or created a pool")


def linux_dependencies(path, *, static=False):
    """Inspect program headers and linkage, not libc identity or execution."""
    data = path.read_bytes()
    need(len(data) >= 64 and data[:7] == b"\x7fELF\x02\x01\x01", "expected a Linux ELF64 executable")
    kind, machine, version, entry, phoff = struct.unpack_from("<HHIQQ", data, 16)
    ehsize, entsize, count = struct.unpack_from("<HHH", data, 52)
    need(kind in (2, 3) and machine == 62 and version == 1 and entry != 0
         and ehsize == 64 and entsize == 56 and phoff >= ehsize
         and 0 < count <= 128 and phoff + entsize * count <= len(data),
         "invalid or mismatched Linux program headers")
    loads, interp, dynamic = [], [], []
    for i in range(count):
        kind, _, off, addr, _, size, _, _ = struct.unpack_from("<IIQQQQQQ", data, phoff + i * entsize)
        need(off + size <= len(data), "invalid ELF file range")
        if kind == 1:
            loads.append((off, addr, size))
        if kind == 2:
            dynamic.append((off, size))
        if kind == 3:
            interp.append(data[off:off + size])
    if static:
        need(not interp, "static Linux binary must not contain PT_INTERP")
    else:
        need(interp == [b"/lib64/ld-linux-x86-64.so.2\x00"] and len(dynamic) == 1,
             "expected the GNU x86-64 system loader")
    need(len(dynamic) <= 1, "multiple ELF dynamic segments")
    tags = {}
    if dynamic:
        offset, size = dynamic[0]
        need(size != 0 and size % 16 == 0, "incomplete ELF dynamic entry")
        for start in range(offset, offset + size, 16):
            key, value = struct.unpack_from("<qQ", data, start)
            if key == 0:
                break
            tags.setdefault(key, []).append(value)
        else:
            raise ValueError("ELF dynamic segment has no terminating tag")
    need(15 not in tags and 29 not in tags, "package must not embed RPATH or RUNPATH")
    if static:
        need(1 not in tags, "static Linux binary must not contain DT_NEEDED")
        return []
    need(5 in tags and 10 in tags, "missing ELF dynamic string table")
    addr, size = tags[5][0], tags[10][0]
    for offset, base, length in loads:
        if base <= addr and addr - base + size <= length:
            strings = data[offset + addr - base:offset + addr - base + size]
            break
    else:
        raise ValueError("ELF string table is not file-backed")
    libraries = []
    for at in tags.get(1, []):
        end = strings.find(b"\x00", at)
        need(0 <= at < end, "invalid ELF dependency name")
        libraries.append(strings[at:end].decode("ascii"))
    need("libc.so.6" in libraries, "expected the GNU standard C library")
    need(set(libraries) <= {
        "ld-linux-x86-64.so.2", "libc.so.6", "libgcc_s.so.1", "libm.so.6",
        "libpthread.so.0", "librt.so.1", "libdl.so.2", "libutil.so.1",
    }, f"unexpected Linux dependency: {libraries!r}")
    return libraries


def linux_child_limit(as_mib):
    if as_mib is None:
        return None
    need(sys.platform == "linux" and 1 <= as_mib <= 4096,
         "--linux-as-mib requires Linux and a limit in 1..4096 MiB")
    import resource

    # Local, single-threaded QA only. Pre-exec Linux RLIMIT_AS is not a
    # whole-machine/provider cap and does not restrict CPU or networking.
    def apply():
        cap = as_mib * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))

    return apply


def smoke_stop(command, exe, examples, cwd, env, preexec):
    """Check that stopping one finite job does not stop its peer."""
    for name in ("west", "east"):
        command("create", examples / "hosting" / f"{name}.toybox")
    with subprocess.Popen(
        [str(exe), "start", "west", "east", "--json"], cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=preexec,
    ) as owner:
        def await_usage(count):
            deadline = time.monotonic() + 5
            while True:
                stats = command("stats")
                if stats["running"] == count:
                    need(stats["used"] == {"cpu": count, "memory": count * (8 << 20), "storage": 0},
                         "unexpected live reservation after start/stop")
                    return
                need(owner.poll() is None and time.monotonic() < deadline,
                     f"foreground owner exited early or timed out waiting for {count} active jobs")
                time.sleep(0.02)

        try:
            await_usage(2)
            command("stop", "west")
            await_usage(1)
            states = {row["name"]: row["state"] for row in command("list")}
            need(states == {"west": "stopped", "east": "running"},
                 "stopping one guest affected the other")
            command("stop", "east")
            out, err = owner.communicate(timeout=5)
            report = json.loads(out)
            need(owner.returncode == 1 and not err and report["ok"] is False
                 and report["error"]["code"] == "E_STOPPED",
                 "foreground stop did not return the expected outcome")
            outcomes = {g["name"]: g["error"]["code"] for g in report["data"]}
            need(outcomes == {"west": "E_STOPPED", "east": "E_STOPPED"},
                 "unexpected outcomes after stopping both guests")
            await_usage(0)
        finally:
            if owner.poll() is None:
                owner.kill()
                owner.wait(timeout=5)
    for name in ("west", "east"):
        command("remove", name)
    need(command("list") == [], "stop smoke left a registration behind")


def smoke_load_retry(command, examples, cwd, hello):
    """An ordinary missing second input releases the batch; restore and retry once."""
    with (examples / "hello.wasm").open("rb") as source:
        greeting = source.read(108)
    need(len(greeting) == 107
         and sha256(greeting).hexdigest() == "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5",
         "preparation retry requires the exact reviewed greeting fixture")
    directory = cwd / "load retry"
    directory.mkdir()
    names = ("retry-first", "retry-second")
    for name in names:
        (directory / f"{name}.wasm").write_bytes(greeting)
        manifest = directory / f"{name}.toybox"
        manifest.write_text(
            f'name = "{name}"\nentry = "{name}.wasm"\nruntime = "wasm"\n'
            'memory = "8MiB"\nstorage = "32KiB"\ncpu = "0.125core"\nfuel = 100000\n'
            'filesystem = "none"\nnetwork = "deny"\nrestart = "never"\n',
            encoding="ascii", newline="\n",
        )
        command("create", manifest)

    def check_records(state, fuel, error, log):
        rows = command("list")
        need(len(rows) == 2 and {row["name"] for row in rows} == set(names),
             "preparation retry lost or duplicated a registration")
        for row in rows:
            stored_error = row["error"]
            error_matches = (stored_error is None if error is None
                             else isinstance(stored_error, dict) and stored_error.get("code") == error)
            need(row["limits"] == {"cpu": 125, "memory": 8 << 20, "storage": 32 << 10}
                 and row["state"] == state and type(row["fuel_used"]) is int
                 and row["fuel_used"] == fuel and error_matches,
                 f"unexpected persisted preparation retry state for {row['name']}")
            need(command("logs", row["name"]) == log,
                 f"unexpected persisted preparation retry log for {row['name']}")

    idle = command("stats")
    need(idle["running"] == 0 and idle["used"] == {"cpu": 0, "memory": 0, "storage": 0},
         "preparation retry needs a clean idle pool")
    second = directory / f"{names[1]}.wasm"
    held = second.with_suffix(".held")
    second.replace(held)
    command("start", *names, error="E_IO", expect_no_reports=True)
    check_records("failed", 0, "E_IO", "")
    need(command("stats") == idle, "preparation failure left reservations or changed pool capacity")

    need(not second.exists() and held.read_bytes() == greeting, "staged greeting bytes changed")
    held.replace(second)
    need(second.read_bytes() == greeting, "restored greeting bytes differ")
    reports = command("start", *names)
    expected = {
        name: {"name": name, "fuel_used": 70, "logs": hello, "error": None} for name in names
    }
    need(len(reports) == 2 and {row["name"]: row for row in reports} == expected,
         "explicit preparation retry did not return two exact greetings")
    check_records("succeeded", 70, None, hello)
    need(command("stats") == idle, "successful retry left reservations or changed pool capacity")
    for name in names:
        command("remove", name)
    need(command("list") == [], "preparation retry smoke left a registration behind")


def smoke(root, metadata, exe, scratch, expects_python, as_mib=None, exercise_stop=False,
          exercise_load_retry=False):
    system, arches, _ = TARGETS[metadata["target"]]
    need(system == platform.system() and platform.machine().lower() in arches,
         f"not on a native test host for {metadata['target']}")
    freezer_checked = inspect_freezer(root, metadata)
    freezer_pair_checked = inspect_freezer_pair(root, metadata)
    cwd = scratch / "operator data"
    empty_path = scratch / "empty PATH"
    home = scratch / "home"
    for directory in (cwd, empty_path, home):
        directory.mkdir()
    pool = cwd / "pool"
    env = {
        "TOYBOXES_HOME": str(pool),
        "PATH": str(empty_path),
        "HOME": str(home),
        "USERPROFILE": str(home),
        "TMP": str(cwd),
        "TEMP": str(cwd),
        "LC_ALL": "C",
    }
    if os.name == "nt":
        for key in ("SYSTEMROOT", "WINDIR"):
            if key in os.environ:
                env[key] = os.environ[key]
    else:
        need(exe.stat().st_mode & stat.S_IXUSR, "binary is missing executable ZIP metadata")

    preexec = linux_child_limit(as_mib)

    def command(*args, error=None, expect_no_reports=False):
        result = subprocess.run(
            [str(exe), *map(str, args), "--json"], cwd=cwd, env=env,
            capture_output=True, timeout=20, preexec_fn=preexec,
        )
        need(not result.stderr, f"unexpected stderr for {args[0]}: {result.stderr[:256]!r}")
        envelope = json.loads(result.stdout)
        need(isinstance(envelope, dict), "invalid JSON response")
        if error is None:
            need(result.returncode == 0 and envelope.get("ok") is True,
                 f"{args[0]} failed: {envelope!r}")
            return envelope.get("data")
        need(result.returncode != 0 and envelope.get("ok") is False
             and envelope.get("error", {}).get("code") == error,
             f"{args[0]} must fail with {error}: {envelope!r}")
        if expect_no_reports:
            need(result.returncode == 1 and "data" not in envelope,
                 f"{args[0]} must exit 1 without any guest reports")
        return None

    hello = "Hello, ToyBoxes!\n"
    examples = root / "examples"
    need(command("--version") == metadata["version"], "binary/ZIP version mismatch")
    need(command("run", examples / "hello.wasm")[0]["logs"] == hello, "unexpected Wasm output")
    if expects_python:
        python = command("run", examples / "python" / "main.py", "--memory", "32MiB")
        need(python[0]["logs"] == "Above 30 : [33, 37]\n", "unexpected standalone Python output")
        report = command("run", examples / "python" / "report.toybox")
        need(report[0]["logs"] == "Above 34 : [37]\n", "unexpected Python manifest output")
        csv_output = command("run", examples / "python" / "csv-report.toybox")
        need(csv_output[0]["logs"] == "West, shed: 27 C\n北口: 33 C\nGreenhouse: 29 C\n",
             "unexpected Python CSV output")
    else:
        command("run", examples / "python" / "main.py", "--memory", "32MiB", error="E_PYTHON_RUNTIME")
    if freezer_checked:
        smoke_freezer(command, examples, pool)
    if freezer_pair_checked:
        smoke_freezer_pair(command, examples, pool)
    need(not pool.exists(), "standalone run unexpectedly initialized a pool")

    command("init", "--memory", "128MiB", "--cpu", "0.5core")
    command("create", examples / "hello.toybox")
    command("create", examples / "receipt.toybox")
    rows = command("start", "hello", "receipt")
    need(len(rows) == 2 and all(r["error"] is None for r in rows), "batch did not finish")
    need(command("logs", "hello") == hello, "persisted log does not match")
    need(command("restart", "hello")[0]["logs"] == hello, "fresh execution on restart did not finish")
    usage = command("stats")
    need(usage["running"] == 0 and all(usage["used"][k] == 0 for k in ("cpu", "memory", "storage")),
         "finished package jobs still hold reservations")
    command("remove", "hello")
    command("remove", "receipt")
    need(command("list") == [], "pool did not become empty after remove")
    if exercise_stop:
        need(metadata["target"] == MUSL_TARGET, "--exercise-stop is for static Linux archives only")
        smoke_stop(command, exe, examples, cwd, env, preexec)
    if exercise_load_retry:
        smoke_load_retry(command, examples, cwd, hello)
    return freezer_checked, freezer_pair_checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--python-runtime", choices=("embedded", "none"), default="embedded")
    parser.add_argument("--linux-as-mib", type=int, help="apply Linux RLIMIT_AS to each CLI child")
    parser.add_argument("--exercise-stop", action="store_true",
                        help="check selective stop and lease release on static Linux")
    parser.add_argument("--exercise-load-retry", action="store_true",
                        help="check batch preparation failure and one explicit retry after restoring its input")
    args = parser.parse_args()
    expects_python = args.python_runtime == "embedded"
    variant = "default" if expects_python else "slim"
    package = args.zip.absolute()
    try:
        digest = check_sidecar(package)
        with tempfile.TemporaryDirectory(prefix="toyboxes-portable-") as temp:
            scratch = Path(temp).resolve()
            root = extract(package, scratch)
            metadata, exe = inspect_package(root, variant)
            target = metadata["target"]
            linux = target in (MUSL_TARGET, "x86_64-unknown-linux-gnu")
            libs = linux_dependencies(exe, static=(target == MUSL_TARGET)) if linux else None
            freezer_checked, freezer_pair_checked = smoke(root, metadata, exe, scratch, expects_python, args.linux_as_mib, args.exercise_stop,
                  exercise_load_retry=args.exercise_load_retry)
        result = {
            "package": package.name, "sha256": digest, "target": target,
            "variant": variant, "linux_needed": libs, "native_smoke": "passed",
            "address_space_limit_mib": args.linux_as_mib, "selective_stop_checked": args.exercise_stop,
        }
        if args.exercise_load_retry:
            result["preparation_retry_checked"] = True
        if freezer_checked:
            result["freezer_file_input_checked"] = True
        if freezer_pair_checked:
            result["freezer_paired_input_checked"] = True
        print(json.dumps(result))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError,
            zipfile.BadZipFile, struct.error) as exc:
        sys.exit(f"Package verification failed: {exc}")


if __name__ == "__main__":
    main()
