import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = tempfile.mkdtemp()
os.environ.setdefault("WT_LEAKS_TRACKER_HOME", HOME)   # must be set before the import
sys.path.insert(0, str(ROOT))
import wt_leaks_tracker as wt  # noqa: E402

OLD = "2000-01-01T00:00:00"


def feed(leaks):
    return {"format": wt.FEED_FORMAT, "leaks": leaks}


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.conn = self.store.conn
        self.addCleanup(self.conn.close)

    def first(self):
        return self.conn.execute("SELECT * FROM vehicles WHERE source='community'").fetchone()

    def test_feed_adds_updates_and_flips_status(self):
        self.assertEqual(wt.apply_feed(self.conn, feed([
            {"id": "a1", "name": "Test Jet", "nation": "USA", "category": "Aircraft", "status": "unused"},
        ]), "feed.json")["feed_new"], 1)
        row = self.first()
        self.assertEqual(row["status"], "leaked")

        self.assertEqual(wt.apply_feed(self.conn, feed([
            {"id": "a1", "name": "Test Jet", "nation": "USA", "category": "Aircraft",
             "status": "added_to_game", "version": "2.61.0.42"},
        ]), "feed.json")["feed_changed"], 1)
        self.assertEqual(self.first()["status"], "added_to_game")
        self.assertEqual(self.first()["release_version"], "2.61.0.42")

    def test_feed_removal_purges_dropped_entries(self):
        wt.apply_feed(self.conn, feed([
            {"id": "a1", "name": "Test Jet", "nation": "USA", "category": "Aircraft", "status": "unused"},
            {"id": "a2", "name": "Other Jet", "nation": "USA", "category": "Aircraft", "status": "unused"},
        ]), "feed.json")
        counts = wt.apply_feed(self.conn, feed([
            {"id": "a2", "name": "Other Jet", "nation": "USA", "category": "Aircraft", "status": "unused"},
        ]), "feed.json")
        self.assertEqual(counts["feed_removed"], 1)
        names = {r["name"] for r in self.conn.execute("SELECT name FROM vehicles WHERE source='community'")}
        self.assertEqual(names, {"Other Jet"})

    def test_empty_feed_with_active_entries_purges_nothing(self):
        wt.apply_feed(self.conn, feed([
            {"id": "a1", "name": "Test Jet", "nation": "USA", "category": "Aircraft", "status": "unused"},
        ]), "feed.json")
        self.assertEqual(wt.apply_feed(self.conn, feed([]), "feed.json")["feed_removed"], 0)
        self.assertIsNotNone(self.first())

    def test_feed_in_game_entries_are_not_tracked(self):
        counts = wt.apply_feed(self.conn, feed([
            {"id": "a1", "name": "Test Jet", "nation": "USA", "category": "Aircraft",
             "status": "added_to_game"},
        ]), "feed.json")
        self.assertEqual(counts["feed_new"], 0)
        self.assertIsNone(self.first())

    def test_purge_archived_respects_zero_days(self):
        wt.apply_feed(self.conn, feed([
            {"id": "a1", "name": "Test Jet", "nation": "USA", "category": "Aircraft", "status": "unused"},
        ]), "feed.json", ts=OLD)
        vid = self.first()["id"]
        self.store.mark_in_game(vid, "2.0.0.0")
        self.conn.execute("UPDATE vehicles SET status_changed_at=?", (OLD,))
        self.assertEqual(wt.purge_archived(self.conn, 0), 0)
        self.assertEqual(wt.purge_archived(self.conn, 30), 1)

    def test_export_feed_writes_json_and_images(self):
        shot = pathlib.Path(HOME) / "shot.png"
        shot.write_bytes(b"\x89PNG fake")
        vid = self.store.add_manual("Export Jet", "USA", "Aircraft", "note", [shot])
        dest = pathlib.Path(tempfile.mkdtemp(dir=HOME))
        n = self.store.export_feed(dest)
        self.assertEqual(n, 1)
        data = (dest / "leaks_feed.json").read_text(encoding="utf-8")
        self.assertIn('"format": ' + f'"{wt.FEED_FORMAT}"', data)
        self.assertIn("Export Jet", data)
        exported = (dest / "images").iterdir()
        self.assertTrue(any(p.is_file() for p in exported))
        self.store.delete(vid)


if __name__ == "__main__":
    unittest.main()
