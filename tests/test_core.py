from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from unitool.core import manifest, parse_numbers, scan, transfer, validate_roots


class TransferTests(unittest.TestCase):
    def setUp(self):
        temp = Path(__file__).resolve().parents[1] / ".tmp"
        temp.mkdir(exist_ok=True)
        self.sandbox = tempfile.TemporaryDirectory(dir=temp)
        self.addCleanup(self.sandbox.cleanup)
        self.root = Path(self.sandbox.name).resolve()
        self.source = self.root / "source"
        self.target = self.root / "target"
        self.source.mkdir()
        self.target.mkdir()

    def file(self, name="container_00123.key", data=b"test certificate container"):
        path = self.source / name
        path.write_bytes(data)
        return path

    def match(self):
        return scan(self.source, self.target, ("00123",))[0]

    def test_parse_markdown_preserves_zeroes_and_removes_duplicates(self):
        self.assertEqual(parse_numbers("| 00123 |\n| --- |\n| 456 |\n00123"), ("00123", "456"))

    def test_search_substring_first_level_and_filter(self):
        self.file()
        nested = self.source / "unrelated"
        nested.mkdir()
        (nested / "00123.txt").write_text("hidden")
        (self.source / "folder_00123").mkdir()
        self.assertEqual(len(scan(self.source, self.target, ("00123",))), 2)
        self.assertEqual(len(scan(self.source, self.target, ("00123",), "files")), 1)
        self.assertEqual(len(scan(self.source, self.target, ("00123",), "folders")), 1)

    def test_copy_preserves_original_and_bytes(self):
        source = self.file(data=bytes(range(256)) * 100)
        transfer(self.match(), self.source, self.target)
        self.assertTrue(source.exists())
        self.assertEqual(manifest(source), manifest(self.target / source.name))

    def test_move_nested_folder_with_empty_directory(self):
        folder = self.source / "00123"
        (folder / "empty").mkdir(parents=True)
        (folder / "data").write_bytes(b"payload")
        expected = manifest(folder)
        transfer(self.match(), self.source, self.target, move=True)
        self.assertFalse(folder.exists())
        self.assertEqual(manifest(self.target / folder.name), expected)

    def test_conflict_created_after_preview_never_overwritten(self):
        source = self.file()
        item = self.match()
        destination = self.target / source.name
        destination.write_bytes(b"existing")
        self.assertTrue(transfer(item, self.source, self.target, True).startswith("Пропущено"))
        self.assertEqual(destination.read_bytes(), b"existing")
        self.assertTrue(source.exists())

    def test_changed_source_rejected(self):
        source = self.file()
        item = self.match()
        source.write_bytes(b"changed content with different length")
        with self.assertRaises(ValueError):
            transfer(item, self.source, self.target, True)
        self.assertTrue(source.exists())
        self.assertFalse((self.target / source.name).exists())

    def test_nested_roots_rejected_both_directions(self):
        for a, b in [(self.source, self.source), (self.root, self.source), (self.source, self.root)]:
            with self.assertRaises(ValueError):
                validate_roots(a, b)

    def test_copy_failure_keeps_original(self):
        source = self.file()
        with patch("unitool.core.copy_exclusive", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(RuntimeError, "Источник сохранён"):
                transfer(self.match(), self.source, self.target, True)
        self.assertTrue(source.exists())

    def test_corrupt_copy_prevents_deletion(self):
        source = self.file()
        def corrupt(src, dst):
            dst.write_bytes(b"corrupt")
        with patch("unitool.core.copy_exclusive", side_effect=corrupt):
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                transfer(self.match(), self.source, self.target, True)
        self.assertTrue(source.exists())

    def test_source_change_during_copy_prevents_deletion(self):
        source = self.file()
        def changing(src, dst):
            dst.write_bytes(src.read_bytes())
            src.write_bytes(b"new version")
        with patch("unitool.core.copy_exclusive", side_effect=changing):
            with self.assertRaises(RuntimeError):
                transfer(self.match(), self.source, self.target, True)
        self.assertEqual(source.read_bytes(), b"new version")

    def test_link_inside_folder_rejected(self):
        folder = self.source / "00123"
        folder.mkdir()
        child = folder / "link"
        child.write_bytes(b"placeholder")
        with patch("unitool.core.is_link", side_effect=lambda p: p == child):
            with self.assertRaises(ValueError):
                transfer(self.match(), self.source, self.target, True)
        self.assertTrue(child.exists())
        self.assertFalse((self.target / folder.name).exists())


if __name__ == "__main__":
    unittest.main()
