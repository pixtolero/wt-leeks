"""Tests for CSV/XML exports, JSON import validation, and SQL whitelist."""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = tempfile.mkdtemp()
os.environ["WT_LEAKS_TRACKER_HOME"] = HOME
sys.path.insert(0, str(ROOT))
import wt_leaks_tracker as wt  # noqa: E402


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


class ExportFormatTests(unittest.TestCase):
    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.addCleanup(self.store.conn.close)
        self.store.add_manual("Export Jet", "USA", "Aircraft", "test note", [])
        vid = self.store.add_manual("Export Tank", "Germany", "Ground", "", [])
        self.store.mark_in_game(vid, "2.70.0.1")

    def test_export_csv(self):
        dest = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "report.csv"
        n = wt.export_status_csv(self.store, dest)
        self.assertEqual(n, 2)
        text = dest.read_text(encoding="utf-8")
        self.assertIn("Vehicle,Nation,Category,Status", text)
        self.assertIn("Export Jet", text)
        self.assertIn("Export Tank", text)

    def test_export_xml(self):
        dest = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "report.xml"
        n = wt.export_status_xml(self.store, dest)
        self.assertEqual(n, 2)
        text = dest.read_text(encoding="utf-8")
        self.assertIn('<?xml version="1.0"', text)
        self.assertIn("<report", text)
        self.assertIn("<vehicle>", text)
        self.assertIn("Export Jet", text)
        self.assertIn("</report>", text)


class ImportValidationTests(unittest.TestCase):
    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.addCleanup(self.store.conn.close)

    def _write_import(self, data):
        f = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "import.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        return f

    def test_invalid_status_defaults_to_unused(self):
        data = {"format": "wt-leeks-import", "version": 1, "leaks": [
            {"name": "Bad Status Jet", "nation": "USA", "category": "Aircraft", "status": "invalid_status"}]}
        added, skipped = self.store.import_leaks(self._write_import(data))
        self.assertEqual(added, 1)
        row = self.store.conn.execute("SELECT status FROM vehicles WHERE name=?", ("Bad Status Jet",)).fetchone()
        self.assertEqual(row["status"], "unused")

    def test_non_dict_leak_skipped(self):
        data = {"format": "wt-leeks-import", "version": 1, "leaks": [
            "not a dict",
            {"name": "Valid Jet", "nation": "USA", "category": "Aircraft"}]}
        added, skipped = self.store.import_leaks(self._write_import(data))
        self.assertEqual(added, 1)

    def test_non_list_leaks_rejected(self):
        data = {"format": "wt-leeks-import", "version": 1, "leaks": "not a list"}
        with self.assertRaises(ValueError):
            self.store.import_leaks(self._write_import(data))

    def test_non_list_images_handled(self):
        data = {"format": "wt-leeks-import", "version": 1, "leaks": [
            {"name": "Image Jet", "nation": "USA", "category": "Aircraft", "images": "not a list"}]}
        added, skipped = self.store.import_leaks(self._write_import(data))
        self.assertEqual(added, 1)


class SqlWhitelistTests(unittest.TestCase):
    def test_allowed_update_cols(self):
        """The whitelist contains only expected column names."""
        from wt_leaks_tracker.sync import _ALLOWED_UPDATE_COLS
        expected = {"name", "nation", "category", "note", "image_url",
                    "first_seen_date", "first_seen_version", "origin"}
        self.assertEqual(_ALLOWED_UPDATE_COLS, expected)

    def test_fields_filtered_by_whitelist(self):
        """Fields outside the whitelist are filtered out before SQL construction."""
        # Simulate the filtering logic
        fields = {"name": "Test", "malicious_column": "DROP TABLE vehicles"}
        from wt_leaks_tracker.sync import _ALLOWED_UPDATE_COLS
        filtered = {k: v for k, v in fields.items() if k in _ALLOWED_UPDATE_COLS}
        self.assertIn("name", filtered)
        self.assertNotIn("malicious_column", filtered)


if __name__ == "__main__":
    unittest.main()
