import tempfile
import unittest
from pathlib import Path

from etl import connect, seed, sync


class TestETL(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.source = Path(self.temp.name) / "source.db"
        self.target = Path(self.temp.name) / "target.db"
        seed(self.source)

    def tearDown(self):
        self.temp.cleanup()

    def test_initial_and_repeat(self):
        self.assertEqual(sync(self.source, self.target),
                         {"encounters": 2, "observations": 2, "samples": 4})
        sync(self.source, self.target)
        with connect(self.target) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 4)
            self.assertEqual(db.execute("SELECT label FROM samples WHERE id=1003").fetchone()[0],
                             "C01.01.01")

    def test_incremental_update(self):
        sync(self.source, self.target)
        with connect(self.source) as db:
            db.execute("UPDATE observations SET status=?, modified_at=? WHERE id=?",
                       ("complete", "2026-01-02T10:00:00", 101))
        sync(self.source, self.target)
        with connect(self.target) as db:
            self.assertEqual(db.execute("SELECT status FROM observations WHERE id=101").fetchone()[0],
                             "complete")

    def test_atomic_rollback(self):
        sync(self.source, self.target)
        with connect(self.source) as db:
            db.execute("UPDATE observations SET status=?, modified_at=? WHERE id=?",
                       ("complete", "2026-01-02T10:00:00", 101))
            db.execute("UPDATE samples SET ordinal=0, modified_at=? WHERE id=2001",
                       ("2026-01-02T10:00:00",))
        with self.assertRaises(ValueError):
            sync(self.source, self.target)
        with connect(self.target) as db:
            self.assertEqual(db.execute("SELECT status FROM observations WHERE id=101").fetchone()[0],
                             "pending")
            self.assertEqual(db.execute("SELECT watermark FROM checkpoints").fetchone()[0],
                             "2026-01-01T09:00:00")


if __name__ == "__main__":
    unittest.main()
