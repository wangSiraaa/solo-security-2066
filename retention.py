"""Register storage objects and record their actual processing purposes."""
import argparse
import json
import sqlite3


def open_store(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS storage_object (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS processing (
            sequence INTEGER PRIMARY KEY,
            object_id TEXT NOT NULL REFERENCES storage_object(id),
            purpose TEXT NOT NULL, day TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS processing_no_update BEFORE UPDATE ON processing
            BEGIN SELECT RAISE(ABORT, 'processing records are append-only'); END;
        CREATE TRIGGER IF NOT EXISTS processing_no_delete BEFORE DELETE ON processing
            BEGIN SELECT RAISE(ABORT, 'processing records are append-only'); END;
    """)
    return db


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="retention.db")
    commands = parser.add_subparsers(dest="action", required=True)
    for name, args in (
        ("register", ("object_id", "owner", "kind")),
        ("process", ("object_id", "purpose", "day")),
        ("show", ("object_id",)),
    ):
        sub = commands.add_parser(name)
        for arg in args:
            sub.add_argument(arg)
    inputs = parser.parse_args()
    with open_store(inputs.db) as db:
        if inputs.action == "register":
            db.execute("INSERT INTO storage_object VALUES (?, ?, ?)",
                       (inputs.object_id, inputs.owner, inputs.kind))
        if inputs.action == "process":
            db.execute("INSERT INTO processing(object_id, purpose, day) VALUES (?, ?, ?)",
                       (inputs.object_id, inputs.purpose, inputs.day))
        item = db.execute("SELECT * FROM storage_object WHERE id=?", (inputs.object_id,)).fetchone()
        if item is None:
            raise SystemExit("unknown storage object")
        events = db.execute("SELECT * FROM processing WHERE object_id=? ORDER BY sequence",
                            (inputs.object_id,))
        print(json.dumps({"object": dict(item), "processing": [dict(row) for row in events]}))


if __name__ == "__main__":
    main()
