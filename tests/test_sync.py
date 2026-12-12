import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = tempfile.mkdtemp()
os.environ["WT_LEAKS_TRACKER_HOME"] = HOME   # must be set before the import
sys.path.insert(0, str(ROOT))
import wt_leak_tracker as wt  # noqa: E402

FEED = {"format": wt.FEED_FORMAT, "leaks": [
    {"id": "a1", "name": "Test Jet", "nation": "USA", "category": "Aircraft", "status": "unused"}]}
OLD = "2000-01-01T00:00:00"


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.conn = self.store.conn
        self.addCleanup(self.conn.close)
        self.page = (ROOT / "packaging" / "test-site.html").read_text(encoding="utf-8")

    def site_sync(self):
        wt.apply_sync(self.conn, *wt.parse_site(self.page))

    def confirm(self, vid):
        with self.conn:
            self.conn.execute("INSERT INTO api_match_reviews(vehicle_id,identifier,version,detected_at) "
                              "VALUES (?,'x','2.0.0.0',?)", (vid, wt.now()))
        self.store.decide_api_review(vid, True)

    def first(self, source):
        return self.conn.execute("SELECT * FROM vehicles WHERE source=? ORDER BY id", (source,)).fetchone()

    def age_all(self):
        with self.conn:
            self.conn.execute("UPDATE vehicles SET status_changed_at=?", (OLD,))

    def test_purge_keeps_active_leaks(self):
        wt.apply_feed(self.conn, FEED, "feed.json", ts=OLD)
        self.assertEqual(wt.purge_archived(self.conn, 30), 0)
        self.assertEqual(self.first("community")["status"], "leaked")

    def test_purge_still_removes_old_in_game_entries(self):
        wt.apply_feed(self.conn, FEED, "feed.json", ts=OLD)
        vid = self.first("community")["id"]
        self.store.mark_in_game(vid, "")
        self.age_all()
        self.assertEqual(wt.purge_archived(self.conn, 30), 1)

    def test_confirmed_site_entry_stays_in_game_and_is_not_recreated(self):
        self.site_sync()
        row = self.first("gszabi99")
        self.confirm(row["id"])
        self.site_sync()
        self.assertEqual(self.store.vehicle(row["id"])["status"], "added_to_game")
        self.age_all()
        wt.purge_archived(self.conn, 30)
        self.site_sync()
        self.assertIsNone(self.conn.execute("SELECT 1 FROM vehicles WHERE uid=?", (row["uid"],)).fetchone())

    def test_confirmed_feed_entry_is_not_recreated_after_purge(self):
        wt.apply_feed(self.conn, FEED, "feed.json")
        self.confirm(self.first("community")["id"])
        self.age_all()
        wt.purge_archived(self.conn, 30)
        self.assertEqual(wt.apply_feed(self.conn, FEED, "feed.json")["feed_new"], 0)

    def test_match_confirmed_by_older_version_is_restored(self):
        self.site_sync()
        vid = self.first("gszabi99")["id"]
        with self.conn:    # state left by the bug: review confirmed, entry back to unused
            self.conn.execute("INSERT INTO api_match_reviews(vehicle_id,identifier,detected_at,decision) "
                              "VALUES (?,'x',?,'confirmed')", (vid, wt.now()))
        wt.connect(self.db).close()
        self.assertEqual(self.store.vehicle(vid)["status"], "added_to_game")

    def test_report_counts_leaked_entries(self):
        wt.apply_feed(self.conn, FEED, "feed.json")
        out = self.db.with_name("report.md")
        wt.export_status_markdown(self.store, out)
        text = out.read_text(encoding="utf-8")
        self.assertIn("**Leaked: 1**", text)
        self.assertNotIn("| leaked |", text)


class UpdateCheckTests(unittest.TestCase):
    def check(self, payload=None, error=None):
        response = mock.Mock(**{"json.return_value": payload})
        with mock.patch.object(wt.requests, "get", return_value=response, side_effect=error):
            return wt.check_for_update("0.1.5")

    def test_newer_release_is_reported(self):
        self.assertEqual(self.check({"tag_name": "v0.1.10"}), "0.1.10")

    def test_same_or_older_release_is_ignored(self):
        self.assertIsNone(self.check({"tag_name": "v0.1.5"}))
        self.assertIsNone(self.check({"tag_name": "v0.1.4"}))

    def test_failures_are_silent(self):
        self.assertIsNone(self.check(error=wt.requests.ConnectionError()))
        self.assertIsNone(self.check({"message": "rate limit"}))
        self.assertIsNone(self.check([]))
        self.assertIsNone(self.check({"tag_name": "nightly"}))


if __name__ == "__main__":
    unittest.main()
