"""Source-bundle regressions, using no network or model."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools.package_share import build_archive, collect_files, verify_archive


class PackageTests(unittest.TestCase):
    def test_checkout_examples_work_without_private_runs(self):
        files = collect_files()
        self.assertIn("examples/codegen_evidence_v3/cards.json", files)
        self.assertIn(".gitignore", files)
        self.assertTrue(all(not name.startswith(("runs/", "cache/", "feedback/", "data/", ".git/"))
                            for name in files))

    def test_repeat_build_is_identical_and_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.zip", Path(tmp) / "b.zip"
            first, second = build_archive(a), build_archive(b)
            self.assertEqual(first["sha256"], second["sha256"])
            self.assertEqual(verify_archive(a)["files"], first["files"])
            with zipfile.ZipFile(a) as archive:
                manifest = json.loads(archive.read("SHARE_MANIFEST.json"))
                for name, record in manifest["files"].items():
                    self.assertEqual(record["sha256"], hashlib.sha256(archive.read(name)).hexdigest())

    def test_existing_output_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "existing.zip"
            path.write_bytes(b"existing data")
            with self.assertRaises(FileExistsError):
                build_archive(path)
            self.assertEqual(path.read_bytes(), b"existing data")

    def test_changed_payload_fails_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            original, changed = Path(tmp) / "a.zip", Path(tmp) / "tampered.zip"
            build_archive(original)
            with zipfile.ZipFile(original) as source, zipfile.ZipFile(changed, "w") as target:
                for name in source.namelist():
                    target.writestr(name, b"tampered" if name == "README.md" else source.read(name))
            with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                verify_archive(changed)

    def test_missing_sources_leave_no_partial_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "broken.zip"
            with self.assertRaises((FileNotFoundError, ValueError)):
                build_archive(output, root=Path(tmp) / "empty")
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
