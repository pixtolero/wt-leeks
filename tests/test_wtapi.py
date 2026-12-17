import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = tempfile.mkdtemp()
os.environ.setdefault("WT_LEAKS_TRACKER_HOME", HOME)   # must be set before the import
sys.path.insert(0, str(ROOT))
import wt_leaks_tracker as wt  # noqa: E402
from wt_leaks_tracker import wtapi  # noqa: E402

CATALOGUE = [
    {"identifier": "MiG-29", "country": "ussr", "vehicle_type": "fighter"},
    {"identifier": "Leopard_2A7V", "country": "germany", "vehicle_type": "mbt"},
    {"identifier": "F-16A", "country": "usa", "vehicle_type": "fighter"},
]


def api_catalogue():
    return [dict(v) for v in CATALOGUE]


class WtApiMatchingTests(unittest.TestCase):
    def test_score_requires_full_name_inside_identifier(self):
        self.assertGreater(wtapi._wt_api_match_score("MiG-29", "MiG-29"), 0)
        self.assertEqual(wtapi._wt_api_match_score("MiG-29S", "MiG-29"), 0)

    def test_category_gates(self):
        self.assertTrue(wtapi._wt_api_category_matches("Aircraft", "fighter"))
        self.assertFalse(wtapi._wt_api_category_matches("Ground", "fighter"))
        self.assertFalse(wtapi._wt_api_category_matches("Other", "fighter"))


class WtApiSyncTests(unittest.TestCase):
    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.conn = self.store.conn
        self.addCleanup(self.conn.close)

    def test_first_sync_is_a_baseline_without_reviews(self):
        with mock.patch.object(wtapi, "fetch_wt_api_vehicles", api_catalogue):
            counts = wt.apply_wt_api_sync(self.conn)
        self.assertEqual(counts["api_baseline"], len(CATALOGUE))
        self.assertEqual(counts.get("api_review", 0), 0)
        self.assertIsNone(self.store.api_review(1))

    def test_new_identifier_creates_a_pending_review_not_a_status_change(self):
        with mock.patch.object(wtapi, "fetch_wt_api_vehicles", lambda: CATALOGUE[1:]):
            wt.apply_wt_api_sync(self.conn)
        vid = self.store.add_manual("MiG-29", "USSR", "Aircraft", "", [])
        with mock.patch.object(wtapi, "fetch_wt_api_vehicles", api_catalogue), \
             mock.patch.object(wtapi, "_wt_api_detail_version", lambda ident: "2.61.0.42"):
            counts = wt.apply_wt_api_sync(self.conn)
        self.assertEqual(counts["api_review"], 1)
        review = self.store.api_review(vid)
        self.assertEqual(review["identifier"], "MiG-29")
        self.assertEqual(review["decision"], "pending")
        self.assertEqual(review["version"], "2.61.0.42")
        self.assertEqual(self.store.vehicle(vid)["status"], "unused")

    def test_nation_mismatch_is_ignored(self):
        with mock.patch.object(wtapi, "fetch_wt_api_vehicles", lambda: CATALOGUE[1:]):
            wt.apply_wt_api_sync(self.conn)
        vid = self.store.add_manual("MiG-29", "USA", "Aircraft", "", [])
        with mock.patch.object(wtapi, "fetch_wt_api_vehicles", api_catalogue):
            counts = wt.apply_wt_api_sync(self.conn)
        self.assertEqual(counts["api_review"], 0)
        self.assertIsNone(self.store.api_review(vid))


if __name__ == "__main__":
    unittest.main()
