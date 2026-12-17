import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = tempfile.mkdtemp()
os.environ.setdefault("WT_LEAKS_TRACKER_HOME", HOME)   # must be set before the import
sys.path.insert(0, str(ROOT))
import wt_leaks_tracker as wt  # noqa: E402
from wt_leaks_tracker.cli import main  # noqa: E402


class CliTests(unittest.TestCase):
    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"
        self.store = wt.Store(self.db)
        self.addCleanup(self.store.conn.close)
        self.store.add_manual("Listed Jet", "USA", "Aircraft", "note", [])
        vid = self.store.add_manual("In-game Jet", "USSR", "Ground", "", [])
        self.store.mark_in_game(vid, "2.61.0.42")
        # main() opens the default database, so point db.connect at this test's file
        old_db = wt.db.DB_PATH
        wt.db.DB_PATH = self.db
        self.addCleanup(setattr, wt.db, "DB_PATH", old_db)

    def run_main(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(list(argv))
        return code, out.getvalue()

    def test_list_text_and_json(self):
        code, out = self.run_main("--list")
        self.assertEqual(code, 0)
        self.assertIn("Listed Jet", out)
        self.assertIn("In-game Jet", out)
        code, out = self.run_main("--list", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(len(data), 2)
        by_name = {v["name"]: v for v in data}
        self.assertEqual(by_name["In-game Jet"]["status"], "added_to_game")
        self.assertEqual(by_name["In-game Jet"]["release_version"], "2.61.0.42")

    def test_export_markdown_with_out(self):
        dest = pathlib.Path(HOME) / "report-cli.md"
        code, out = self.run_main("--export", "md", "--out", str(dest))
        self.assertEqual(code, 0)
        self.assertIn(str(dest), out)
        text = dest.read_text(encoding="utf-8")
        self.assertIn("Listed Jet", text)
        self.assertIn("**In game: 1**", text)

    def test_export_default_filename(self):
        cwd = pathlib.Path(tempfile.mkdtemp(dir=HOME))
        old_cwd = pathlib.Path.cwd()
        self.addCleanup(lambda: os.chdir(old_cwd))
        os.chdir(cwd)
        code, _ = self.run_main("--export", "md")
        self.assertEqual(code, 0)
        expected = cwd / f"wt-leaks-report-{__import__('datetime').date.today().isoformat()}.md"
        self.assertTrue(expected.is_file())


if __name__ == "__main__":
    unittest.main()
