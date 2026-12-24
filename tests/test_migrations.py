"""Tests for the database migration system."""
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
from wt_leaks_tracker.migrations import MIGRATIONS, apply_migrations  # noqa: E402


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.db = pathlib.Path(tempfile.mkdtemp(dir=HOME)) / "leaks.db"

    def test_migrations_tracked_in_meta(self):
        """Migrations are recorded in the meta table after connect()."""
        conn = wt.connect(self.db)
        rows = conn.execute("SELECT key FROM meta WHERE key LIKE 'migration.%'").fetchall()
        conn.close()
        self.assertEqual(len(rows), len(MIGRATIONS))
        keys = {r[0] for r in rows}
        for version, _ in MIGRATIONS:
            self.assertIn(f"migration.{version}", keys)

    def test_migrations_only_applied_once(self):
        """Reconnecting does not re-apply migrations."""
        conn1 = wt.connect(self.db)
        conn1.close()

        # Manually add a column marker to detect re-application
        conn2 = wt.connect(self.db)
        # If migrations re-ran, they would try to ALTER TABLE again and fail
        # (or the meta would have duplicate entries, but INSERT OR REPLACE prevents that)
        rows = conn2.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'migration.%'").fetchone()
        conn2.close()
        self.assertEqual(rows[0], len(MIGRATIONS))

    def test_migration_adds_columns(self):
        """Migrations add the expected columns to existing tables."""
        conn = wt.connect(self.db)
        # Check api_match_reviews has the new columns
        cols = {r[1] for r in conn.execute("PRAGMA table_info(api_match_reviews)")}
        self.assertIn("previous_status", cols)
        self.assertIn("previous_release_version", cols)
        # Check vehicles has image_path
        vcols = {r[1] for r in conn.execute("PRAGMA table_info(vehicles)")}
        self.assertIn("image_path", vcols)
        conn.close()

    def test_apply_migrations_idempotent(self):
        """Calling apply_migrations multiple times is safe."""
        conn = wt.connect(self.db)
        # Apply again manually - should be a no-op
        apply_migrations(conn)
        apply_migrations(conn)
        rows = conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'migration.%'").fetchone()
        conn.close()
        self.assertEqual(rows[0], len(MIGRATIONS))


if __name__ == "__main__":
    unittest.main()
