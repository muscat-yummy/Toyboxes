#!/usr/bin/env python3
"""Run a trusted static Slim ZIP in pinned Alpine userspace; no runtime install."""

import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ROOTFS_SHA = "56e2810205c17a5dff78cdd7b2c2af4ccdef16f18d765d5bb0f527438b136676"
SIZE_CAP = 12 << 20
EXPANDED_CAP = 48 << 20
ENTRY_CAP = 4096
ZIP_CAP = 32 << 20
AS_LIMIT = 128 << 20
TARGET = "x86_64-unknown-linux-musl"
HEX = re.compile(r"[0-9a-f]{64}\Z")


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def stage_blob(source, target, limit):
    if not stat.S_ISREG(source.lstat().st_mode):
        raise ValueError("expected a regular input file")
    with source.open("rb") as entry:
        meta = os.fstat(entry.fileno())
        if not stat.S_ISREG(meta.st_mode) or not 0 < meta.st_size <= limit:
            raise ValueError("input file exceeds the test limit")
        data = entry.read(limit + 1)
    if len(data) != meta.st_size:
        raise ValueError("input changed size during the read")
    with target.open("xb") as staged:
        staged.write(data)


def extract_alpine(rootfs, root):
    count = 0
    total = 0

    def filter_entry(item, directory):
        nonlocal count, total
        count += 1
        path = PurePosixPath(item.name)
        if count > ENTRY_CAP or path.is_absolute() or ".." in path.parts:
            raise ValueError("unexpected Alpine archive entry count or path")
        if item.isfile():
            total += item.size
            if total > EXPANDED_CAP:
                raise ValueError("expanded Alpine archive exceeds test limit")
        if item.issym() and item.linkname.startswith("/"):
            # A link like /bin/busybox refers to the image root, not the
            # build host's /. Rewrite to the equivalent image-relative link.
            target = "/" + posixpath.normpath(item.linkname).lstrip("/")
            relative = posixpath.relpath(target, "/" + str(path.parent))
            item = item.replace(linkname=relative)
        return tarfile.data_filter(item, directory)

    with tarfile.open(rootfs, "r|gz") as archive:
        archive.extractall(root, filter=filter_entry)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rootfs", type=Path, required=True, help="official Alpine 3.23.8 x86-64 minirootfs")
    parser.add_argument("--archive", type=Path, required=True, help="trusted static Slim ZIP and sibling .zip.sha256")
    parser.add_argument("--zip-sha256", required=True, help="expected exact ZIP SHA-256, from the release evidence")
    parser.add_argument("--check-pool-batches", choices=("legacy", "diagnostics"),
                        help="also check finite batches and the exact E_POOL messages for a known build")
    args = parser.parse_args()
    if sys.platform != "linux" or os.uname().machine != "x86_64" or os.geteuid() == 0:
        parser.error("run this test as a non-root user on Linux x86-64")
    bwrap, prlimit = shutil.which("bwrap"), shutil.which("prlimit")
    if not bwrap or not prlimit:
        parser.error("the maintainer test requires bwrap and prlimit")
    if not HEX.fullmatch(args.zip_sha256):
        parser.error("--zip-sha256 must be 64 lowercase hexadecimal digits")

    rootfs, package = args.rootfs.absolute(), args.archive.absolute()
    helpers = runpy.run_path(str(ROOT / "scripts" / "smoke-package.py"))

    with tempfile.TemporaryDirectory(prefix="toyboxes-alpine-") as path:
        scratch = Path(path).resolve()
        system, work, extract_dir, inputs = (scratch / name for name in
                                              ("alpine", "work", "package", "inputs"))
        for directory in (system, work, extract_dir, inputs):
            directory.mkdir()
        rootfs_copy = inputs / "rootfs.tgz"
        stage_blob(rootfs, rootfs_copy, SIZE_CAP)
        if sha(rootfs_copy) != ROOTFS_SHA:
            raise ValueError("Alpine minirootfs does not match the pinned image")
        package_copy = inputs / package.name
        stage_blob(package, package_copy, ZIP_CAP)
        stage_blob(package.with_suffix(".zip.sha256"), package_copy.with_suffix(".zip.sha256"), 512)
        if helpers["check_sidecar"](package_copy) != args.zip_sha256:
            raise ValueError("ZIP differs from the exact artifact being tested")
        extract_alpine(rootfs_copy, system)
        # Mount points must exist before the image itself is made read-only.
        (system / "work").mkdir(exist_ok=True)
        (system / "archive").mkdir(exist_ok=True)
        (system / "verify.sh").touch(exist_ok=False)
        staged = helpers["extract"](package_copy, extract_dir)
        metadata, binary = helpers["inspect_package"](staged, "slim")
        if metadata["target"] != TARGET or helpers["linux_dependencies"](binary, static=True):
            raise ValueError("not the expected static Slim target")
        # This test sets up a disposable filesystem, not a network policy.
        # The trusted shell script uses no network services or credentials.
        extra_mounts, argv = [], ["/bin/sh", "/verify.sh", "/archive",
                                  metadata["binary_sha256"], metadata["version"]]
        if args.check_pool_batches:
            (system / "verify-current.sh").touch(exist_ok=False)
            extra_mounts = ["--ro-bind", str(ROOT / "scripts" / "smoke-current-static.sh"),
                            "/verify-current.sh"]
            argv[1] = "/verify-current.sh"
            argv.append(args.check_pool_batches)
        subprocess.run([
            prlimit, f"--as={AS_LIMIT}", "--", bwrap, "--unshare-user", "--unshare-pid",
            "--unshare-ipc", "--unshare-uts", "--uid", "1000", "--gid", "1000",
            "--cap-drop", "ALL", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", str(system), "/", "--proc", "/proc", "--dev", "/dev",
            "--tmpfs", "/tmp", "--bind", str(work), "/work", "--ro-bind", str(staged), "/archive",
            "--ro-bind", str(ROOT / "scripts" / "smoke-alpine.sh"), "/verify.sh",
            "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/work", "--chdir", "/work",
            *extra_mounts, *argv,
        ], check=True, timeout=35)
        print(f"Verified exact ZIP: {args.zip_sha256}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, tarfile.TarError, subprocess.SubprocessError) as error:
        sys.exit(f"Alpine acceptance failed: {error}")
