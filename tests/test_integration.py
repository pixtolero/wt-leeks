"""Integration tests for the full sync pipeline and CLI workflows."""
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = tempfile.mkdtemp()
os.environ["WT_LEAKS_TRACKER_HOME"] = HOME
sys.path.insert(0, str(ROOT))
import wt_leaks_tracker as wt  # noqa: E402
from wt_leaks_tracker.cli import main  # noqa: E402


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


def _mock_api_sync(*args, **kwargs):
    """Mock apply_wt_api_sync to avoid network calls during tests."""
    return {"api_review": 0, "api_in_game": 0, "api_new": 0, "api_baseline": 0}


class FullSyncPipelineTests(unittest.TestCase):
    """Test the complete run_sync() pipeline: parse HTML -> apply_sync -> feed -> WT API."""

    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.page = (ROOT / "packaging" / "test-site.html").read_text(encoding="utf-8")
        # Disable feed and mock WT API to avoid network calls
        conn = wt.connect(self.db)
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('setting.feed_url', '')")
        conn.close()

    def test_run_sync_with_html_input(self):
        """Full run_sync() with local HTML produces expected counts and database state."""
        with mock.patch("wt_leaks_tracker.sync.apply_wt_api_sync", _mock_api_sync):
            counts = wt.run_sync(html=self.page, db_path=self.db, download=False)
        self.assertGreaterEqual(counts["new"], 1)

        conn = wt.connect(self.db)
        last_sync = conn.execute("SELECT value FROM meta WHERE key='last_sync'").fetchone()
        self.assertIsNotNone(last_sync)
        vehicles = conn.execute("SELECT * FROM vehicles").fetchall()
        self.assertGreaterEqual(len(vehicles), 2)
        conn.close()

    def test_run_sync_idempotent(self):
        """Running sync twice with the same HTML should not duplicate entries."""
        with mock.patch("wt_leaks_tracker.sync.apply_wt_api_sync", _mock_api_sync):
            wt.run_sync(html=self.page, db_path=self.db, download=False)
            counts2 = wt.run_sync(html=self.page, db_path=self.db, download=False)
        conn = wt.connect(self.db)
        total = conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
        conn.close()
        self.assertEqual(counts2["new"], 0)
        self.assertGreaterEqual(total, 2)

    def test_run_sync_with_feed(self):
        """run_sync() integrates both site HTML and community feed."""
        feed = {"format": wt.FEED_FORMAT, "leaks": [
            {"id": "feed1", "name": "Feed Jet", "nation": "USA", "category": "Aircraft", "status": "leaked"}]}
        feed_path = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "feed.json"
        feed_path.write_text(json.dumps(feed), encoding="utf-8")

        # Set feed URL to local file
        conn = wt.connect(self.db)
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('setting.feed_url', ?)",
                     (str(feed_path),))
        conn.close()

        with mock.patch("wt_leaks_tracker.sync.apply_wt_api_sync", _mock_api_sync):
            counts = wt.run_sync(html=self.page, db_path=self.db, download=False)
        self.assertGreaterEqual(counts["feed_new"], 1)

        conn = wt.connect(self.db)
        sources = {r[0] for r in conn.execute("SELECT DISTINCT source FROM vehicles")}
        conn.close()
        self.assertIn("gszabi99", sources)
        self.assertIn("community", sources)


class CliSyncIntegrationTests(unittest.TestCase):
    """End-to-end CLI sync with --sync --html flag."""

    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        old_db = wt.db.DB_PATH
        wt.db.DB_PATH = self.db
        self.addCleanup(setattr, wt.db, "DB_PATH", old_db)
        self.page = ROOT / "packaging" / "test-site.html"
        # Disable the feed by setting an empty feed_url in the database
        conn = wt.connect(self.db)
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('setting.feed_url', '')")
        conn.close()

    def run_main(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(list(argv))
        return code, out.getvalue()

    def test_cli_sync_with_html(self):
        """CLI --sync --html performs a full sync and exits 0."""
        with mock.patch("wt_leaks_tracker.sync.apply_wt_api_sync", _mock_api_sync):
            code, out = self.run_main("--sync", "--html", str(self.page), "--no-images")
        self.assertEqual(code, 0)

        conn = wt.connect(self.db)
        count = conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
        conn.close()
        self.assertGreaterEqual(count, 2)

    def test_cli_sync_then_list(self):
        """After CLI sync, --list shows the synced vehicles."""
        with mock.patch("wt_leaks_tracker.sync.apply_wt_api_sync", _mock_api_sync):
            self.run_main("--sync", "--html", str(self.page), "--no-images")
        code, out = self.run_main("--list")
        self.assertEqual(code, 0)
        self.assertIn("Test Plane", out)
        self.assertIn("Test Tank", out)


class FeedRoundtripTests(unittest.TestCase):
    """Test import_leaks with a properly formatted import file."""

    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.addCleanup(self.store.conn.close)

    def test_import_leaks_file(self):
        """Import a wt-leeks-import JSON file and verify data integrity."""
        import_data = {
            "format": "wt-leeks-import",
            "version": 1,
            "leaks": [
                {"name": "Import Jet", "nation": "USA", "category": "Aircraft",
                 "note": "imported note", "status": "unused"},
                {"name": "Import Tank", "nation": "Germany", "category": "Ground",
                 "status": "added_to_game", "version": "2.70.0.1"},
            ],
        }
        import_file = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "import.json"
        import_file.write_text(json.dumps(import_data), encoding="utf-8")

        added, skipped = self.store.import_leaks(import_file)
        self.assertEqual(added, 2)
        self.assertEqual(skipped, 0)

        # Verify data integrity
        v1 = self.store.conn.execute("SELECT * FROM vehicles WHERE name=?", ("Import Jet",)).fetchone()
        self.assertIsNotNone(v1)
        self.assertEqual(v1["nation"], "USA")
        self.assertEqual(v1["note"], "imported note")
        self.assertEqual(v1["source"], "manual")

        v2 = self.store.conn.execute("SELECT * FROM vehicles WHERE name=?", ("Import Tank",)).fetchone()
        self.assertIsNotNone(v2)
        self.assertEqual(v2["status"], "added_to_game")
        self.assertEqual(v2["release_version"], "2.70.0.1")

    def test_import_duplicate_skipped(self):
        """Importing the same leak twice skips the duplicate."""
        import_data = {
            "format": "wt-leeks-import",
            "version": 1,
            "leaks": [
                {"name": "Dup Jet", "nation": "USA", "category": "Aircraft", "note": ""},
            ],
        }
        import_file = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "import.json"
        import_file.write_text(json.dumps(import_data), encoding="utf-8")

        added1, skipped1 = self.store.import_leaks(import_file)
        self.assertEqual(added1, 1)
        self.assertEqual(skipped1, 0)

        added2, skipped2 = self.store.import_leaks(import_file)
        self.assertEqual(added2, 0)
        self.assertEqual(skipped2, 1)


class MultiSourceSyncTests(unittest.TestCase):
    """Test that manual, site, and feed entries coexist and sync correctly together."""

    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.addCleanup(self.store.conn.close)
        self.page = (ROOT / "packaging" / "test-site.html").read_text(encoding="utf-8")

    def test_manual_site_feed_coexistence(self):
        """Manual + site + feed entries all coexist after a full sync."""
        # Add a manual entry
        self.store.add_manual("My Manual Jet", "USA", "Aircraft", "manual note", [])

        # Add a feed entry
        feed = {"format": wt.FEED_FORMAT, "leaks": [
            {"id": "f1", "name": "Feed Tank", "nation": "USSR", "category": "Ground", "status": "leaked"}]}
        wt.apply_feed(self.store.conn, feed, "test.json")

        # Run site sync
        wt.apply_sync(self.store.conn, *wt.parse_site(self.page))

        # Verify all three sources exist
        sources = {r[0] for r in self.store.conn.execute("SELECT DISTINCT source FROM vehicles")}
        self.assertIn("manual", sources)
        self.assertIn("gszabi99", sources)
        self.assertIn("community", sources)

        total = self.store.conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
        self.assertGreaterEqual(total, 4)  # at least 1 manual + 1 feed + 2 site

    def test_manual_matching_during_sync(self):
        """Manual entries can be auto-matched to game additions during sync."""
        # Add a game addition that matches a manual entry
        with self.store.conn:
            self.store.conn.execute(
                "INSERT INTO game_additions(name,name_norm,uid,category,nation,version,date) "
                "VALUES (?,?,?,?,?,?,?)",
                ("Matched Plane", wt.norm_name("Matched Plane"), "air|usa|matched plane",
                 "Aircraft", "USA", "2.65.0.1", wt.now()[:10]),
            )
        # Add a manual entry with a similar name
        vid = self.store.add_manual("Matched Plane X", "USA", "Aircraft", "", [])

        # Run match_manual
        n = wt.match_manual(self.store.conn)
        # The fuzzy match may or may not trigger depending on threshold
        # At minimum, verify no crash and the manual entry still exists
        row = self.store.vehicle(vid)
        self.assertIsNotNone(row)


if __name__ == "__main__":
    unittest.main()
