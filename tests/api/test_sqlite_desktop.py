from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from qstudio_api.db import Database
from qstudio_api.db.sqlite_schema import initialize


ROOT = Path(__file__).resolve().parents[2]


class SQLiteDesktopTests(unittest.TestCase):
    def test_all_migrations_build_embedded_schema(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "research.sqlite3"
            self.assertEqual(initialize(path, ROOT / "database" / "migrations"), list(range(1, 12)))
            db = Database(f"sqlite:///{path}")
            with db.tx() as tx:
                self.assertEqual(tx.fetchval("SELECT count(*) FROM plans"), 5)
                self.assertEqual(tx.fetchval("SELECT name FROM sqlite_master WHERE name = 'execution_jobs'"), "execution_jobs")
            db.close()

    def test_json_and_timestamp_values_match_postgres_interface(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "research.sqlite3"
            initialize(path, ROOT / "database" / "migrations")
            db = Database(f"sqlite:///{path}")
            with db.tx() as tx:
                row = tx.fetchone("SELECT entitlements, created_at FROM plans WHERE id = 'free'")
                self.assertIsInstance(row["entitlements"], dict)
                self.assertIsNotNone(row["created_at"].tzinfo)
            db.close()

    def test_numeric_placeholders_and_returning_work(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "research.sqlite3"
            initialize(path, ROOT / "database" / "migrations")
            db = Database(f"sqlite:///{path}")
            with db.tx() as tx:
                row = tx.fetchone("INSERT INTO users(email, display_name, status) VALUES($1,$2,'active') RETURNING id", "local@example.invalid", "Local")
                self.assertRegex(str(row["id"]), r"^[0-9a-f-]{36}$")
            db.close()


if __name__ == "__main__":
    unittest.main()
