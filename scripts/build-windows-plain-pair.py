"""Build one native Windows Slim comparison pair from the two exact Git trees."""

import argparse
import hashlib
import io
import json
import os
import platform
import re
import struct
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath


TARGET = "x86_64-pc-windows-msvc"
RUST = "1.100.1"
RUST_COMMIT = "20ddd01716a87c0fcf06ae4752d85a4abc15bcdf"
STOCK = "04c1011081bc0a1dcd077896f5c360cd15cc5f05"
CANDIDATE = "9ae7c3bac47094cbcfc39e7abbec097a3c6b34c3"
TREES = {
    STOCK: "ac50538776a2cac6be17bc53a49375deb7258d3d",
    CANDIDATE: "6d52b8e0685a60294b2a813182821f0ffb570054",
}
CHANGES = {
    "M\tagents.log",
    "A\tdocs/plain-output-performance.md",
    "A\tresearch/output-speed/build.json",
    "A\tresearch/output-speed/paired-41.json",
    "A\tresearch/output-speed/preregistration.md",
    "A\tresearch/output-speed/station-log-template.wat",
    "A\tresearch/output-speed/station-log.py",
    "A\tscripts/bench-plain-output.py",
    "M\tsrc/main.rs",
    "A\tsrc/plain_tests.rs",
    "A\ttests/plain_output.rs",
}
COMMON = {
    "Cargo.toml": "7819ec011e90b8017c15c00c5c1d6020a06d32ab02526220bb4faedbc7064f43",
    "Cargo.lock": "8c9620ac8e4295cce948ae2a4c002cfa04c7bdaa96d37b94d63dee84428a1b05",
    "examples/hello.wasm": "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5",
}
MAIN = {
    STOCK: "74dcedec5c2787c3d230df8dd6ba062b80b5878c17e76d7f60fc741925f57382",
    CANDIDATE: "a9465ecc0181014acb3993f40630ab7966966471428d7359c110b55b6439088e",
}
FIXTURES = {
    "station-log.wat": (145501, "a93ceebe3890831d47db155d1b5ac8823751d673339c6998b3f4a0871f309144"),
    "station-log.tsv": (46653, "db3a861fc124a8387ae2de69c1b88434a041247571ee05d341c25ea61cb1188c"),
    "station-log.wasm": (46757, "c59c27432142a3d7818ffc826ca9f39bb76687ad0c0bc9043f2945d6eccbe074"),
}
RELEASE = ["--release", "--locked", "--offline", "--no-default-features", "--target", TARGET, "-j", "2"]
PROFILE = {"opt-level": "s", "strip": "symbols", "lto": "thin", "codegen-units": 1}
LIMIT = 8 * 1024 * 1024


class BuildGuard(Exception):
    """Bounded static diagnostic."""


def require(ok, reason):
    if not ok:
        raise BuildGuard(reason)


def capture(args, cwd, env, stage, timeout=15):
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=timeout)
    if result.returncode:
        print(f"{stage} failed (exit {result.returncode})", file=sys.stderr)
        raise BuildGuard("build subprocess failed")
    return result.stdout


def sha(data):
    return hashlib.sha256(data).hexdigest()


def identity(data):
    return {"bytes": len(data), "sha256": sha(data)}


def new_file(path, data):
    with path.open("xb") as output:
        output.write(data)


def read_bounded(path, size=LIMIT):
    with path.open("rb") as handle:
        data = handle.read(size + 1)
    require(len(data) <= size, "oversize build input or result")
    return data


def safe_name(name):
    path = PurePosixPath(name)
    require(bool(name) and str(path) == name and not path.is_absolute()
            and all(re.fullmatch(r"[A-Za-z0-9._-]+", p) and p not in (".", "..")
                    and not p.endswith(".")
                    and not re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", p.split(".")[0])
                    for p in path.parts), "unexpected Git path")
    return path


def snapshot(dest, revision, git):
    """Verify every archive file against its Git blob, independent of Git's EOL settings."""
    inventory = {}
    folded = set()
    total = 0
    for row in git("ls-tree", "-rlz", revision).split(b"\0"):
        if not row:
            continue
        info, name = row.decode("ascii").split("\t", 1)
        mode, kind, oid, length = info.split()
        path = safe_name(name)
        require(mode == "100644" and kind == "blob" and re.fullmatch("[0-9a-f]{40}", oid)
                and name.casefold() not in folded, "unexpected Git blob or collision")
        folded.add(name.casefold())
        total += int(length)
        inventory[name] = (path, oid, int(length))
    require(0 < len(inventory) <= 512 and total <= LIMIT, "source tree exceeded bounds")
    archive = git("archive", "--format=tar", revision)
    require(len(archive) <= LIMIT, "archive exceeded bounds")
    dest.mkdir()
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as stream:
        for item in stream:
            if item.isdir():
                safe_name(item.name)
                continue
            require(item.isfile() and item.name in inventory and item.name not in seen,
                    "unexpected or duplicate archive member")
            path, oid, length = inventory[item.name]
            require(item.size == length, "Git archive member size mismatch")
            data = stream.extractfile(item).read()
            blob = hashlib.sha1(f"blob {length}\0".encode("ascii") + data).hexdigest()
            require(blob == oid, "raw Git archive blob mismatch")
            output = dest.joinpath(*path.parts)
            output.parent.mkdir(exist_ok=True, parents=True)
            new_file(output, data)
            seen.add(item.name)
    require(seen == inventory.keys(), "Git archive inventory mismatch")
    pins = {**COMMON, "src/main.rs": MAIN[revision]}
    require(all(sha(read_bounded(dest / name)) == digest for name, digest in pins.items()),
            "independent source pin mismatch")
    return {"git_tree": TREES[revision], "tracked_files": len(seen), "source_bytes": total,
            "pinned_sha256": pins}


def pe_bytes(path):
    data = read_bounded(path)
    require(len(data) >= 128 and data[:2] == b"MZ", "missing PE DOS header")
    offset = struct.unpack_from("<I", data, 0x3c)[0]
    require(0x40 <= offset <= len(data) - 26 and data[offset:offset+4] == b"PE\0\0"
            and struct.unpack_from("<H", data, offset + 4)[0] == 0x8664
            and struct.unpack_from("<H", data, offset + 22)[0] & 0x2002 == 0x0002
            and struct.unpack_from("<H", data, offset + 24)[0] == 0x20b,
            "expected native x64 PE32+ executable")
    return data


def compiler_artifact(output, name, kind, expected):
    rows = [json.loads(line) for line in output.splitlines() if line.startswith(b"{")]
    artifacts = [row for row in rows if row.get("reason") == "compiler-artifact"
                 and row["target"]["name"] == name and row["target"]["kind"] == [kind]]
    require(len(artifacts) == 1, "missing or duplicate Cargo compiler artifact")
    artifact = artifacts[0]
    require(artifact.get("fresh") is False and artifact.get("executable")
            and Path(artifact["executable"]).resolve() == expected.resolve()
            and artifact.get("features") == [] and
            any(row.get("reason") == "build-finished" and row.get("success") is True for row in rows),
            "wrong flavor or not a fresh successful Cargo build")


def run(source, scratch):
    require(sys.platform == "win32" and platform.machine().upper() == "AMD64"
            and struct.calcsize("P") == 8, "native Windows x64 Python required")
    require(scratch.is_dir() and not any(scratch.iterdir())
            and scratch.resolve().is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
            and scratch.resolve() != Path(os.environ["RUNNER_TEMP"]).resolve(),
            "scratch must be an empty owned subdirectory of RUNNER_TEMP")
    for path in (scratch, *scratch.parents):
        require(not (path / ".cargo" / "config").exists()
                and not (path / ".cargo" / "config.toml").exists(), "unexpected ancestor Cargo config")

    def git(*args):
        return capture(["git", "--no-replace-objects", *args], source, None, "source verification")

    require(git("rev-parse", "HEAD").strip().decode("ascii") == CANDIDATE, "wrong checkout")
    for revision, tree in TREES.items():
        require(git("rev-parse", revision + "^{tree}").strip().decode("ascii") == tree,
                "wrong source tree")
    headers = git("cat-file", "commit", CANDIDATE).split(b"\n\n", 1)[0].splitlines()
    require([line for line in headers if line.startswith(b"parent ")]
            == [b"parent " + STOCK.encode("ascii")], "wrong candidate parent")
    delta = git("diff", "--no-renames", "--name-status", STOCK, CANDIDATE).decode("ascii").splitlines()
    require(len(delta) == len(CHANGES) and set(delta) == CHANGES, "unexpected compared changes")

    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("CARGO_", "RUST", "RUSTC_", "CC_", "CXX_", "CFLAGS_", "LDFLAGS_"))
           or k.upper() == "RUSTUP_HOME"}
    env["CARGO_HOME"] = str(scratch / "cargo-home")
    env["CARGO_INCREMENTAL"] = "0"
    cargo = ["cargo", "+" + RUST]
    staged = scratch / "source"
    builds, sources = {}, {}

    compiler = capture(["rustc", "+" + RUST, "-vV"], scratch, env, "rustc identity").decode("ascii")
    version = dict(line.split(": ", 1) for line in compiler.splitlines() if ": " in line)
    require(version.get("commit-hash") == RUST_COMMIT and version.get("host") == TARGET
            and version.get("release") == RUST, "unexpected Rust compiler")
    cargo_version = capture([*cargo, "--version"], scratch, env, "cargo identity").decode("ascii").strip()
    require(cargo_version.startswith("cargo " + RUST + " ("), "unexpected Cargo version")

    for arm, revision in (("baseline", STOCK), ("candidate", CANDIDATE)):
        sources[arm] = snapshot(staged, revision, git)
        out = scratch / arm
        out.mkdir()
        target_dir = out / "target"
        require(not target_dir.exists(), "target must be fresh")
        if arm == "baseline":
            capture([*cargo, "fetch", "--locked", "--target", TARGET], staged, env, "locked fetch", 180)
        messages = capture([*cargo, "build", *RELEASE, "--bin", "toyboxes", "--target-dir", str(target_dir),
                            "--message-format=json-render-diagnostics"], staged, env, arm + " build", 480)
        release = target_dir / TARGET / "release"
        executable = release / "toyboxes.exe"
        compiler_artifact(messages, "toyboxes", "bin", executable)
        payload = pe_bytes(executable)
        new_file(out / "toyboxes.exe", payload)
        builds[arm] = identity(payload)
        if arm == "baseline":
            staged.rename(scratch / "baseline-source")

    assembler_target = scratch / "assembler-target"
    require(not assembler_target.exists(), "assembler target must be fresh")
    messages = capture([*cargo, "build", *RELEASE, "--example", "assemble", "--target-dir",
                        str(assembler_target), "--message-format=json-render-diagnostics"],
                       staged, env, "assembler build", 480)
    assemble = assembler_target / TARGET / "release" / "examples" / "assemble.exe"
    compiler_artifact(messages, "assemble", "example", assemble)
    assembler = identity(pe_bytes(assemble))

    fixture = scratch / "fixture"
    capture([sys.executable, str(staged / "research/output-speed/station-log.py"),
             "--out-dir", str(fixture)], staged, env, "fixture generation")
    for name in ("station-log.wat", "station-log.tsv"):
        length, digest = FIXTURES[name]
        require(identity(read_bounded(fixture / name, length)) == {"bytes": length, "sha256": digest},
                "generated fixture differs before assembly")
    capture([str(assemble), str(fixture / "station-log.wat"), str(fixture / "station-log.wasm")],
            staged, env, "fixture assembly")
    length, digest = FIXTURES["station-log.wasm"]
    require(identity(read_bounded(fixture / "station-log.wasm", length)) == {"bytes": length, "sha256": digest},
            "assembled fixture differs")
    require(builds["baseline"]["sha256"] != builds["candidate"]["sha256"], "build outputs are identical")
    receipt = {"schema": 1, "target": TARGET, "rust": RUST, "rust_commit": RUST_COMMIT,
               "cargo": cargo_version, "baseline_commit": STOCK, "candidate_commit": CANDIDATE,
               "tracked_delta": sorted(CHANGES), "sources": sources, "profile": PROFILE, "build_flags": RELEASE,
               "binaries": builds, "assembler": assembler, "compiler_artifacts_fresh": True,
               "fixtures": {name: {"bytes": size, "sha256": digest}
                            for name, (size, digest) in sorted(FIXTURES.items())}}
    receipt_bytes = (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode("ascii")
    require(len(receipt_bytes) <= 8192, "receipt exceeded bounds")
    new_file(scratch / "build.json", receipt_bytes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    try:
        run(args.source.resolve(strict=True), args.scratch.resolve(strict=True))
    except BuildGuard as error:
        print(f"Build guard: {error}", file=sys.stderr)
        return 1
    except (KeyError, OSError, ValueError, subprocess.SubprocessError, tarfile.TarError):
        # An uncaught traceback or TimeoutExpired command line could disclose private runner paths.
        print("Windows plain comparison build or provenance check failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
