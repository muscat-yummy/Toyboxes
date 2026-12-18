"""Small validation fixtures for the independent package smoke checker."""
from io import BytesIO
from pathlib import Path
import hashlib
import runpy
import stat
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

functions = runpy.run_path(str(Path(__file__).with_name("smoke-package.py")))
validate = functions["validate_members"]
sidecar = functions["check_sidecar"]
extract = functions["extract"]
sha = functions["sha"]
linux_dependencies = functions["linux_dependencies"]
verify_static_notices = functions["verify_static_notices"]
STEM = "ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-gnu"


def make_zip(dest, entries):
    with ZipFile(dest, "w") as writer:
        for name, data in entries:
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            writer.writestr(info, data)


def elf_headers(*records):
    """Tiny header fixtures for a data parser only. Never launch these files."""
    records = records or ((1, b""),)  # A PT_LOAD header, with no dynamic segment.
    header = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01",
                         3, 62, 1, 4096, 64, 0, 0, 64, 56, len(records), 0, 0, 0)
    start = len(header) + len(records) * 56
    headers, payloads = bytearray(), bytearray()
    for kind, payload in records:
        pos = start + len(payloads)
        headers.extend(struct.pack("<IIQQQQQQ", kind, 4, pos, 0, 0, len(payload), len(payload), 1))
        payloads.extend(payload)
    return header + headers + payloads


def dynamic_tags(*tags):
    return b"".join(struct.pack("<qQ", tag, 0) for tag in (*tags, 0))


class PackageValidation(unittest.TestCase):
    def member_check(self, *entries):
        data = BytesIO()
        make_zip(data, entries)
        with ZipFile(data) as reader:
            validate(reader, STEM)

    def test_extraction_preserves_files_within_expected_root(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / f"{STEM}.zip"
            make_zip(path, [(f"{STEM}/docs/install.md", b"notes\n")])
            path.with_suffix(".zip.sha256").write_text(f"{sha(path)}  {path.name}\n", encoding="ascii")
            self.assertEqual(sidecar(path), sha(path))
            root = extract(path, Path(temp) / "extract")
            self.assertEqual(root.name, STEM)
            self.assertEqual((root / "docs" / "install.md").read_bytes(), b"notes\n")

    def test_sha256_mismatch_refuses_the_archive(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / f"{STEM}.zip"
            make_zip(path, [(f"{STEM}/docs/install.md", b"notes\n")])
            path.with_suffix(".zip.sha256").write_text(f"{'0' * 64}  {path.name}\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                sidecar(path)
            path.with_suffix(".zip.sha256").write_text(f"{sha(path)}  other.zip\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "must name exactly this ZIP"):
                sidecar(path)

    def test_member_names_and_collisions_are_rejected_before_extraction(self):
        cases = [
            ([("other/docs/readme.md", b"hello")], "expected root"),
            ([(f"{STEM}/docs/guide.", b"hello")], "nonportable path"),
            ([(f"{STEM}/docs/guide.md", b"hello"), (f"{STEM}/docs/Guide.md", b"again")],
             "case-conflicting"),
            ([(f"{STEM}/docs", b"file"), (f"{STEM}/docs/install.md", b"also a file")],
             "used as a directory"),
        ]
        for entries, expected in cases:
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                self.member_check(*entries)

    def test_check_size_limits_with_small_test_entries(self):
        with patch.dict(validate.__globals__, MAX_ENTRY=1):
            with self.assertRaisesRegex(ValueError, "ZIP entry exceeds"):
                self.member_check((f"{STEM}/docs/guide.md", b"ok"))
        with patch.dict(validate.__globals__, MAX_EXPANDED=3):
            with self.assertRaisesRegex(ValueError, "total expanded size"):
                self.member_check(
                    (f"{STEM}/docs/guide.md", b"abc"),
                    (f"{STEM}/docs/setup.md", b"def"),
                )


class LinuxLinkageValidation(unittest.TestCase):
    def inspect(self, data, static=True):
        with TemporaryDirectory() as tmp:
            image = Path(tmp) / "header-fixture.elf"
            image.write_bytes(data)
            return linux_dependencies(image, static=static)

    def test_static_allows_no_dynamic_segment_or_self_relocation_tags(self):
        self.assertEqual(self.inspect(elf_headers()), [])
        # Static PIE can have a PT_DYNAMIC segment even without a loader.
        self.assertEqual(self.inspect(elf_headers((2, dynamic_tags(0x6ffffffb)))), [])

    def test_static_refuses_any_dynamic_dependency_or_path(self):
        cases = [
            (elf_headers((3, b"/lib64/ld-linux-x86-64.so.2\x00")), "PT_INTERP"),
            (elf_headers((2, dynamic_tags(1))), "DT_NEEDED"),
            (elf_headers((2, dynamic_tags(15))), "RPATH or RUNPATH"),
            (elf_headers((2, dynamic_tags(29))), "RPATH or RUNPATH"),
        ]
        for shape, expected in cases:
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                self.inspect(shape)
        with self.assertRaisesRegex(ValueError, "expected the GNU"):
            self.inspect(elf_headers(), static=False)

    def test_malformed_dynamic_metadata_fails_closed(self):
        for payload, reason in [(b"bad", "incomplete"), (struct.pack("<qQ", 7, 0), "no terminating tag")]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.inspect(elf_headers((2, payload)))


class StaticNoticeValidation(unittest.TestCase):
    def test_exact_notice_bytes_required(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            notice = root / "test-notice.txt"
            notice.write_bytes(b"notice\n")
            with patch.dict(verify_static_notices.__globals__, STATIC_NOTICE_SHA256={"test-notice.txt": sha(notice)}):
                verify_static_notices(root)
                notice.write_bytes(b"different text\n")
                with self.assertRaisesRegex(ValueError, "mismatched static toolchain notice"):
                    verify_static_notices(root)
                notice.unlink()
                with self.assertRaisesRegex(ValueError, "missing"):
                    verify_static_notices(root)


class FreezerInventoryValidation(unittest.TestCase):
    samples = {
        "examples/python/freezer-summary.py",
        "examples/python/freezer-summary.toybox",
        "examples/python/freezer-a.bin",
        "examples/python/freezer-b.bin",
        "examples/python/freezer-compare.py",
        "examples/python/freezer-compare.toybox",
    }
    pair_pins = {
        "examples/python/freezer-compare.py": "cdbdbc615918275aca184ba4c86741fb680c4414d414bbaa2f221a6db47e6065",
        "examples/python/freezer-compare.toybox": "3a7018f2312bf5201a3e2d361d8169e2c59afb11830447ce9ffbd04a72d35965",
    }
    targets = {
        "x86_64-unknown-linux-gnu": True,
        "aarch64-apple-darwin": True,
        "x86_64-pc-windows-msvc": True,
        "x86_64-unknown-linux-musl": False,
        "x86_64-apple-darwin": False,
    }

    def test_packager_and_inspector_agree_only_for_exact_supported_default_targets(self):
        package = runpy.run_path(str(Path(__file__).with_name("package.py")))
        read_policy = functions["inspect_freezer"]
        read_pair_policy = functions["inspect_freezer_pair"]
        for target, supported in self.targets.items():
            for variant in ("default", "slim"):
                enabled = supported and variant == "default"
                with self.subTest(target=target, variant=variant), TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    selected = package["package_files"](target, variant)
                    self.assertEqual(
                        {name for name in selected if name.startswith("examples/python/freezer-")},
                        self.samples if enabled else set(),
                    )
                    for name in self.samples & selected.keys():
                        blob, mode = selected[name]
                        self.assertEqual(mode, 0o644)
                        file = root / name
                        file.parent.mkdir(parents=True, exist_ok=True)
                        file.write_bytes(blob)
                    info = {"target": target, "variant": variant}
                    self.assertIs(read_policy(root, info), enabled)
                    self.assertIs(read_pair_policy(root, info), enabled)
                    if enabled:
                        for name, digest in self.pair_pins.items():
                            sample = root / name
                            original = sample.read_bytes()
                            self.assertEqual(hashlib.sha256(original).hexdigest(), digest)
                            sample.write_bytes(bytes([original[0] ^ 1]) + original[1:])
                            with self.assertRaisesRegex(ValueError, "missing or incorrect paired freezer sample"):
                                read_pair_policy(root, info)
                            sample.unlink()
                            with self.assertRaisesRegex(ValueError, "missing or incorrect paired freezer sample"):
                                read_pair_policy(root, info)
                            sample.write_bytes(original)
                        sample = root / "examples/python/freezer-a.bin"
                        original = sample.read_bytes()
                        sample.write_bytes(bytes([original[0] ^ 1]) + original[1:])
                        with self.assertRaisesRegex(ValueError, "missing or incorrect freezer sample"):
                            read_policy(root, info)
                        sample.unlink()
                        with self.assertRaisesRegex(ValueError, "missing or incorrect freezer sample"):
                            read_policy(root, info)
                    else:
                        sample = root / "examples/python/freezer-compare.py"
                        sample.parent.mkdir(parents=True, exist_ok=True)
                        sample.write_bytes(b"ordinary extra sample")
                        with self.assertRaisesRegex(ValueError, "unexpected paired freezer sample"):
                            read_pair_policy(root, info)
                        sample = root / "examples/python/freezer-a.bin"
                        sample.write_bytes(b"ordinary extra sample")
                        with self.assertRaisesRegex(ValueError, "unexpected freezer sample"):
                            read_policy(root, info)


if __name__ == "__main__":
    unittest.main()
