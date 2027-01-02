import base64
import json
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


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.conn = self.store.conn
        self.addCleanup(self.conn.close)

    def test_remove_image_deletes_file_and_logs_it(self):
        shots = [pathlib.Path(tempfile.mkdtemp(dir=HOME)) / name for name in ("a.png", "b.png")]
        for s in shots:
            s.write_bytes(b"png")
        vid = self.store.add_manual("Shot Jet", "USA", "Aircraft", "", shots)
        first, second = self.store.images(vid)
        self.assertEqual(self.store.thumbnails()[vid], first["path"])
        self.store.remove_image(first["id"])
        self.assertFalse(pathlib.Path(first["path"]).exists())
        self.assertEqual([i["id"] for i in self.store.images(vid)], [second["id"]])
        self.assertEqual(self.store.thumbnails()[vid], second["path"])
        self.assertIn("shot_removed", self.store.events(vid)[0]["text"])
        self.assertIn(vid, self.store.last_updates())
        self.store.remove_image(first["id"])   # already gone: nothing happens

    def test_add_update_and_mark_in_game(self):
        vid = self.store.add_manual("Manual Jet", "USA", "Aircraft", "source: forum", [])
        self.assertEqual(self.store.vehicle(vid)["name_norm"], wt.norm_name("Manual Jet"))
        self.store.update(vid, "Manual Jet II", "USA", "Aircraft", "edited")
        row = self.store.vehicle(vid)
        self.assertEqual(row["name"], "Manual Jet II")
        self.assertEqual(row["user_edited"], 1)
        self.store.mark_in_game(vid, "2.61.0.42")
        row = self.store.vehicle(vid)
        self.assertEqual(row["status"], "added_to_game")
        self.assertEqual(row["release_version"], "2.61.0.42")

    def test_add_manual_matches_known_game_addition(self):
        with self.conn:
            self.conn.execute(
                "INSERT INTO game_additions(name,name_norm,uid,category,nation,version,date) "
                "VALUES (?,?,?,?,?,?,?)",
                ("Matched Jet", wt.norm_name("Matched Jet"), "air|usa|matched jet",
                 "Aircraft", "USA", "2.60.0.15", wt.now()[:10]),
            )
        vid = self.store.add_manual("Matched Jet", "USA", "Aircraft", "", [])
        self.assertEqual(self.store.vehicle(vid)["status"], "added_to_game")

    def test_api_review_decision_and_undo(self):
        vid = self.store.add_manual("Review Jet", "USSR", "Aircraft", "", [])
        with self.conn:
            self.conn.execute(
                "INSERT INTO api_match_reviews(vehicle_id,identifier,version,detected_at) VALUES (?,'MiG-29',?,?)",
                (vid, "2.61.0.42", wt.now()),
            )
        review = self.store.api_review(vid)
        self.assertEqual(review["decision"], "pending")
        self.store.decide_api_review(vid, True)
        row = self.store.vehicle(vid)
        self.assertEqual(row["status"], "added_to_game")
        self.store.undo_api_review(vid)
        row = self.store.vehicle(vid)
        self.assertEqual(row["status"], "unused")
        self.assertEqual(self.store.api_review(vid)["decision"], "pending")

    def test_import_leaks_with_embedded_image(self):
        payload = {
            "format": "wt-leeks-import", "version": 1,
            "leaks": [{
                "name": "Imported Jet", "nation": "Germany", "category": "Aircraft",
                "note": "from a friend", "status": "added_to_game", "version": "2.55.0.10",
                "images": [{"filename": "shot.png", "data_b64": base64.b64encode(b"png").decode()}],
            }],
        }
        src = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "import.json"
        src.write_text(json.dumps(payload), encoding="utf-8")
        added, skipped = self.store.import_leaks(src)
        self.assertEqual((added, skipped), (1, 0))
        vid = self.conn.execute("SELECT id FROM vehicles WHERE source='manual'").fetchone()["id"]
        row = self.store.vehicle(vid)
        self.assertEqual(row["status"], "added_to_game")
        self.assertEqual(row["release_version"], "2.55.0.10")
        self.assertEqual(len(self.store.images(vid)), 1)
        added, skipped = self.store.import_leaks(src)
        self.assertEqual((added, skipped), (0, 1))


if __name__ == "__main__":
    unittest.main()
