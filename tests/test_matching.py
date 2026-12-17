import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
os.environ.setdefault("WT_LEAKS_TRACKER_HOME", tempfile.mkdtemp())   # must be set before the import
sys.path.insert(0, str(ROOT))
from wt_leaks_tracker.matching import (  # noqa: E402
    category_group,
    infer_nation,
    make_uid,
    match_score,
    name_variants,
    norm_name,
)


class NormNameTests(unittest.TestCase):
    def test_strips_flags_qualifiers_and_accents(self):
        self.assertEqual(norm_name("Mirage 2000-5F [FR]"), "mirage 2000 5f")
        self.assertEqual(norm_name("Bf 109 G-6 (texture only)"), "bf 109 g 6")
        self.assertEqual(norm_name("Éclair"), "eclair")

    def test_name_variants_keeps_base_form(self):
        v = name_variants("T-72A (export)")
        self.assertIn("t 72a", v)
        self.assertIn("t 72a export", v)


class MatchScoreTests(unittest.TestCase):
    def test_identical_names_score_one(self):
        self.assertEqual(match_score("F-16A [US] (texture only)", "F-16A"), 1.0)

    def test_different_designations_are_rejected(self):
        self.assertEqual(match_score("T-72A", "T-72B"), 0.0)
        self.assertEqual(match_score("F-16A", "F-16C"), 0.0)

    def test_fuzzy_match_within_same_designation(self):
        self.assertGreaterEqual(match_score("Sea Harrier FRS.1", "Harrier FRS.1"), 0.85)


class IdentityTests(unittest.TestCase):
    def test_uid_keeps_flag_but_drops_qualifiers(self):
        self.assertEqual(make_uid("Aircraft", "USA", "B-17G (texture only)"),
                         make_uid("Aircraft", "USA", "B-17G"))
        self.assertNotEqual(make_uid("Aircraft", "USA", "B-17G [CN]"),
                            make_uid("Aircraft", "Germany", "B-17G [DE]"))

    def test_category_group_merges_air(self):
        self.assertEqual(category_group("Aircraft"), "air")
        self.assertEqual(category_group("Helicopters"), "air")
        self.assertEqual(category_group("Naval"), "Naval")


class InferNationTests(unittest.TestCase):
    def test_known_designations(self):
        self.assertEqual(infer_nation("MiG-29"), "USSR")
        self.assertEqual(infer_nation("Spitfire Mk IX"), "Britain")
        self.assertEqual(infer_nation("Ki-43"), "Japan")

    def test_unknown_designation_returns_none(self):
        self.assertIsNone(infer_nation("Totally Unknown Vehicle 9000"))


if __name__ == "__main__":
    unittest.main()
