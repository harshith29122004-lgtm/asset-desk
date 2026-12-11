import csv
import sqlite3
from contextlib import contextmanager
from pathlib import Path

FIELDS = (
    "asset_tag", "serial_number", "device_type", "manufacturer", "model",
    "status", "assigned_to", "country", "purchase_date", "warranty_end", "cost",
)


@contextmanager
def connect(path):
    db = sqlite3.connect(path, isolation_level="IMMEDIATE")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(path, source):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS devices (
                asset_tag TEXT PRIMARY KEY, serial_number TEXT, device_type TEXT NOT NULL,
                manufacturer TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL,
                assigned_to TEXT, country TEXT NOT NULL, purchase_date TEXT,
                warranty_end TEXT, cost REAL, revision INTEGER NOT NULL DEFAULT 1
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS suggestions (
                id INTEGER PRIMARY KEY, asset_tag TEXT NOT NULL REFERENCES devices(asset_tag),
                revision INTEGER NOT NULL, issue TEXT NOT NULL, field TEXT NOT NULL,
                current_value TEXT, proposed_value TEXT NOT NULL,
                reason TEXT NOT NULL, confidence REAL NOT NULL, source TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending',
                UNIQUE(asset_tag, revision, issue)
            )
        """)
        if db.execute("SELECT 1 FROM devices LIMIT 1").fetchone():
            return
        with Path(source).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not set(FIELDS).issubset(reader.fieldnames or []):
                raise ValueError("The CSV is missing required device columns")
            rows = [
                tuple(float(row[k]) if k == "cost" and row[k] else row[k] or None for k in FIELDS)
                for row in reader
            ]
        if not rows:
            raise ValueError("The device CSV has no rows")
        columns = ", ".join(FIELDS)
        placeholders = ", ".join("?" for _ in FIELDS)
        db.executemany(f"INSERT INTO devices ({columns}) VALUES ({placeholders})", rows)
