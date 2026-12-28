"""Synthetic clinical data integration demo. Python 3.10+, standard library only."""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

SOURCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS encounters (
    id INTEGER PRIMARY KEY, clinic TEXT NOT NULL, modified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY, encounter_id INTEGER NOT NULL REFERENCES encounters(id),
    test_code TEXT NOT NULL, status TEXT NOT NULL, modified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY, encounter_id INTEGER NOT NULL REFERENCES encounters(id),
    parent_id INTEGER REFERENCES samples(id), kind TEXT NOT NULL,
    ordinal INTEGER NOT NULL, modified_at TEXT NOT NULL
);
"""
TARGET_SCHEMA = """
CREATE TABLE IF NOT EXISTS encounters (
    id INTEGER PRIMARY KEY, clinic TEXT NOT NULL, modified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY, encounter_id INTEGER NOT NULL REFERENCES encounters(id),
    test_code TEXT NOT NULL, status TEXT NOT NULL, modified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY, encounter_id INTEGER NOT NULL REFERENCES encounters(id),
    parent_id INTEGER REFERENCES samples(id), kind TEXT NOT NULL,
    ordinal INTEGER NOT NULL, label TEXT NOT NULL, modified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checkpoints (
    pipeline TEXT PRIMARY KEY, watermark TEXT NOT NULL
);
"""


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def seed(path: Path) -> None:
    """Generate fictional, non-patient clinical records. Never connect to a live system."""
    with connect(path) as db:
        db.executescript(SOURCE_SCHEMA)
        ts = "2026-01-01T09:00:00"
        db.executemany("INSERT OR IGNORE INTO encounters VALUES (?, ?, ?)", [
            (1, "DEMO_NORTH", ts), (2, "DEMO_SOUTH", ts),
        ])
        db.executemany("INSERT OR IGNORE INTO observations VALUES (?, ?, ?, ?, ?)", [
            (101, 1, "DEMO_TEST_A", "pending", ts),
            (102, 2, "DEMO_TEST_B", "complete", ts),
        ])
        db.executemany("INSERT OR IGNORE INTO samples VALUES (?, ?, ?, ?, ?, ?)", [
            (1001, 1, None, "container", 1, ts),
            (1002, 1, 1001, "subsample", 1, ts),
            (1003, 1, 1002, "section", 1, ts),
            (2001, 2, None, "container", 1, ts),
        ])


def sample_labels(rows: list[sqlite3.Row]) -> dict[int, str]:
    """Derive deterministic labels independent of extraction order."""
    by_id = {row["id"]: row for row in rows}
    labels: dict[int, str] = {}
    levels = {"container": 0, "subsample": 1, "section": 2}

    def visit(key: int, active: frozenset[int] = frozenset()) -> str:
        if key in labels:
            return labels[key]
        if key in active or key not in by_id:
            raise ValueError("Invalid sample hierarchy")
        row = by_id[key]
        kind, parent, ordinal = row["kind"], row["parent_id"], row["ordinal"]
        if kind not in levels or ordinal < 1:
            raise ValueError("Invalid sample type or ordinal")
        if kind == "container":
            if parent is not None:
                raise ValueError("Containers cannot have a parent")
            label = f"C{ordinal:02d}"
        else:
            parent_row = by_id.get(parent)
            if (parent_row is None or parent_row["encounter_id"] != row["encounter_id"]
                    or levels.get(parent_row["kind"]) != levels[kind] - 1):
                raise ValueError("Invalid parent relationship")
            label = f"{visit(parent, active | {key})}.{ordinal:02d}"
        labels[key] = label
        return label

    for key in by_id:
        visit(key)
    return labels


def sync(source: Path, target: Path) -> dict[str, int]:
    """Refresh all records belonging to changed encounters. Commit or roll back together."""
    if source.resolve() == target.resolve():
        raise ValueError("Source and target must be different files")
    if not source.is_file():
        raise FileNotFoundError("Run the seed command first")
    src, dst = connect(source), connect(target)
    try:
        dst.executescript(TARGET_SCHEMA)
        dst.execute("BEGIN IMMEDIATE")
        src.execute("BEGIN")
        checkpoint = dst.execute("SELECT watermark FROM checkpoints WHERE pipeline=?", ("clinical",)).fetchone()
        watermark = checkpoint[0] if checkpoint else ""
        # Inclusive boundary makes equal timestamp arrivals safe on repeated runs.
        changed = src.execute("""
            SELECT id AS encounter_id FROM encounters WHERE modified_at >= ?
            UNION SELECT encounter_id FROM observations WHERE modified_at >= ?
            UNION SELECT encounter_id FROM samples WHERE modified_at >= ?
        """, (watermark, watermark, watermark)).fetchall()
        ids = [r[0] for r in changed]
        counts = {"encounters": 0, "observations": 0, "samples": 0}
        latest = watermark
        for encounter_id in ids:
            enc = src.execute("SELECT * FROM encounters WHERE id=?", (encounter_id,)).fetchone()
            obs = src.execute("SELECT * FROM observations WHERE encounter_id=?", (encounter_id,)).fetchall()
            samples = src.execute("SELECT * FROM samples WHERE encounter_id=?", (encounter_id,)).fetchall()
            labels = sample_labels(samples)
            dst.execute("""
                INSERT INTO encounters VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET clinic=excluded.clinic, modified_at=excluded.modified_at
            """, tuple(enc))
            dst.executemany("""
                INSERT INTO observations VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET encounter_id=excluded.encounter_id,
                  test_code=excluded.test_code, status=excluded.status, modified_at=excluded.modified_at
            """, [tuple(r) for r in obs])
            order = {"container": 0, "subsample": 1, "section": 2}
            samples.sort(key=lambda row: order[row["kind"]])
            dst.executemany("""
                INSERT INTO samples VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET encounter_id=excluded.encounter_id,
                  parent_id=excluded.parent_id, kind=excluded.kind, ordinal=excluded.ordinal,
                  label=excluded.label, modified_at=excluded.modified_at
            """, [(r["id"], r["encounter_id"], r["parent_id"], r["kind"], r["ordinal"],
                    labels[r["id"]], r["modified_at"]) for r in samples])
            counts["encounters"] += 1
            counts["observations"] += len(obs)
            counts["samples"] += len(samples)
            latest = max(latest, enc["modified_at"], *[r["modified_at"] for r in obs + samples])
        dst.execute("""
            INSERT INTO checkpoints VALUES (?, ?)
            ON CONFLICT(pipeline) DO UPDATE SET watermark=excluded.watermark
        """, ("clinical", latest))
        dst.commit()
        return counts
    except Exception:
        dst.rollback()
        raise
    finally:
        src.close()
        dst.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["seed", "sync", "demo"])
    parser.add_argument("--source", type=Path, default=Path("source.db"))
    parser.add_argument("--target", type=Path, default=Path("warehouse.db"))
    args = parser.parse_args()
    if args.command in ("seed", "demo"):
        seed(args.source)
        print("Synthetic source ready.")
    if args.command in ("sync", "demo"):
        print("Records processed:", sync(args.source, args.target))
        with connect(args.target) as db:
            print("Sample labels:", [r[0] for r in db.execute("SELECT label FROM samples ORDER BY id")])


if __name__ == "__main__":
    main()
