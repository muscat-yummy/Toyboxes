"""Small validation fixtures for the independent package smoke checker."""
from io import BytesIO
from pathlib import Path
import runpy
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

functions = runpy.run_path(str(Path(__file__).with_name("smoke-package.py")))
validate = functions["validate_members"]
sidecar = functions["check_sidecar"]
extract = functions["extract"]
sha = functions["sha"]
STEM = "ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-gnu"


def make_zip(dest, entries):
    with ZipFile(dest, "w") as writer:
        for name, data in entries:
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            writer.writestr(info, data)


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


if __name__ == "__main__":
    unittest.main()
