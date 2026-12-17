#!/usr/bin/env python3
"""Verify the two pinned official Actions ZIPs; stage selected bytes without running them."""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import zipfile

COMMIT = "9ccf4a2c2d19941fb60e67e926baffef5f2c81a8"
RUST = "20ddd01716a87c0fcf06ae4752d85a4abc15bcdf"
RUN = 49983045533
PINS = {
    "gnu": (17083109140, 154071747187, 8079097, "2ae139f202e3cad63be64edd48a3038e4159b7deb28e62b1dcd49618c01776c6",
            3849418, "dc7cea8667e4a0e55a6bafe8138e4ce3f3fc6c451e0b75ce69664fee3daba86d",
            1956744, "7855a55254794e5824594424a417f1a7a2d5d5c256358d44e77f230691c0a8d3", 83),
    "musl": (17083964028, 154071746751, 4006249, "7186444995d458bf2fd5325d3508d41a7ae07074d742f8945b6c545a8b99064e",
             4000928, "80129282f4a311caddba34007481a64821481d039c57a97bb35e6ac2c6b05777",
             2052352, "8d501898f5fb3ce6b707c66a6d424d78b88f2db707e127d53623a152aebc63d7", 87),
}


def require(ok):
    if not ok:
        raise ValueError("archive intake verification failed")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verify(data, size, digest):
    require(len(data) == size and sha(data) == digest)
    return data


def members(z, count, cap):
    infos = z.infolist()
    require(len(infos) == count and sum(i.file_size for i in infos) <= cap)
    names = set()
    for i in infos:
        n = i.filename
        require(n == i.orig_filename and n not in names and len(n) <= 250
                and re.fullmatch(r"[A-Za-z0-9_./+ -]+", n)
                and all(p not in ("", ".", "..") for p in n.split("/"))
                and not PurePosixPath(n).is_absolute()
                and stat.S_ISREG(i.external_attr >> 16)
                and i.compress_type == zipfile.ZIP_STORED
                and i.flag_bits in (0, 8) and i.file_size == i.compress_size)
        names.add(n)
    return names


def arm(libc, path):
    artifact, job, size, digest, inner_size, inner_sha, elf_size, elf_sha, count = PINS[libc]
    target = "x86_64-unknown-linux-" + libc
    root = "ToyBoxes-0.1.0-alpha.1-" + target + "-slim"
    inner_name = root + ".zip"
    entry = "slim/" + inner_name
    linkage_name = "slim/ELF-linkage.txt" if libc == "gnu" else "ELF-linkage.txt"
    require(stat.S_ISREG(path.lstat().st_mode))
    with path.open("rb") as f:
        outer = verify(f.read(size + 1), size, digest)
    with zipfile.ZipFile(io.BytesIO(outer)) as z:
        expected = {entry, entry + ".sha256", linkage_name, "BUILD.txt"}
        if libc == "gnu":
            base = "default/" + root.removesuffix("-slim") + ".zip"
            expected |= {base, base + ".sha256", "default/ELF-linkage.txt"}
        require(members(z, len(expected), size) == expected)
        encoded = verify(z.read(entry), inner_size, inner_sha)
        sidecar = z.read(entry + ".sha256")
        require(sidecar.decode("ascii").split() == [inner_sha, inner_name])
        build = z.read("BUILD.txt")
        lines = build.decode("ascii").splitlines()
        require(all(x in lines for x in (f"Source commit: {COMMIT}", f"Target: {target}",
                                         f"commit-hash: {RUST}", "release: 1.100.1")))
        if libc == "musl":
            require("Variant: slim" in lines and "Linker: rust-lld" in lines)
        linkage = z.read(linkage_name)
    with zipfile.ZipFile(io.BytesIO(encoded)) as z:
        require(all(n.startswith(root + "/") for n in members(z, count, inner_size)))
        metadata = z.read(root + "/PACKAGE.json")
        p = json.loads(metadata)
        loader = "/lib64/ld-linux-x86-64.so.2" if libc == "gnu" else None
        require(p["schema_version"] == 1 and p["package"] == "ToyBoxes"
                and p["version"] == "0.1.0-alpha.1" and p["target"] == target
                and p["variant"] == "slim" and p["binary"] == "bin/toyboxes"
                and p["binary_sha256"] == elf_sha and p["image"]["loader"] == loader
                and p["image"]["format"] == "ELF64"
                and p["image"]["libc"] == ("glibc" if libc == "gnu" else "musl"))
        if libc == "musl":
            require(p["image"]["linkage"] == "static")
        elf = verify(z.read(root + "/bin/toyboxes"), elf_size, elf_sha)
        files = {"toyboxes": elf, inner_name: encoded, inner_name + ".sha256": sidecar}
        for name, length in (("hello.toybox", 157), ("hello.wasm", 107)):
            files[name] = z.read(root + "/examples/" + name)
            require(len(files[name]) == length)
    receipt = dict(artifact_id=artifact, job_id=job, target=target, variant="slim",
                   outer_size=size, outer_sha256=digest, inner_size=inner_size,
                   inner_sha256=inner_sha, elf_size=elf_size, elf_sha256=elf_sha,
                   package_sha256=sha(metadata), build_sha256=sha(build),
                   sidecar_sha256=sha(sidecar), hosted_linkage_report_sha256=sha(linkage))
    return files, receipt


def static_elf(path, kind):
    out = subprocess.run(["readelf", "-h", "-l", "-d", "-V", "-W", str(path)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
                         timeout=10, text=True, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    t = out.stdout
    require(not out.stderr and re.search(r"Class:\s+ELF64", t)
            and "Advanced Micro Devices X86-64" in t and not re.search(r"\((RPATH|RUNPATH)\)", t))
    found = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", t)
    loaders = re.findall(r"Requesting program interpreter: ([^\]]+)", t)
    require((loaders == ["/lib64/ld-linux-x86-64.so.2"] and sorted(found) == ["libc.so.6", "libgcc_s.so.1"])
            if kind == "gnu" else (not loaders and not found and not re.search(r"(?m)^\s+INTERP\s", t)))
    versions = sorted(set(re.findall(r"\bGLIBC_[0-9.]+\b", t)),
                      key=lambda s: tuple(map(int, s.removeprefix("GLIBC_").split("."))))
    require(bool(versions) == (kind == "gnu"))
    return dict(interpreter=loaders[0] if loaders else None, needed=sorted(found),
                max_glibc=versions[-1] if versions else None, rpath_or_runpath=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("gnu", "musl", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    args = parser.parse_args()
    arms = {k: arm(k, getattr(args, k)) for k in PINS}
    for n in ("hello.toybox", "hello.wasm"):
        require(arms["gnu"][0][n] == arms["musl"][0][n])
    args.output.mkdir(mode=0o700, exist_ok=False)
    result = dict(source_commit=COMMIT, run_id=RUN, rustc="1.100.1", rustc_commit=RUST,
                  native_execution=False, arms={})
    for kind, (files, receipt) in arms.items():
        stage = args.output / kind
        stage.mkdir(mode=0o700)
        for name, data in files.items():
            p = stage / name
            with p.open("xb") as f:
                f.write(data)
        (stage / "toyboxes").chmod(0o500)
        receipt["static_elf"] = static_elf(stage / "toyboxes", kind)
        result["arms"][kind] = receipt
    result["shared_fixtures_sha256"] = {n: sha(arms["gnu"][0][n]) for n in ("hello.toybox", "hello.wasm")}
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
