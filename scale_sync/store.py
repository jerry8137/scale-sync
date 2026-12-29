from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from scale_sync.models import Reading

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY,
    address TEXT NOT NULL,
    model TEXT NOT NULL,
    weight_kg REAL NOT NULL,
    measured_at TEXT NOT NULL,
    impedance_ohm REAL,
    impedance_high_ohm REAL,
    heart_rate_bpm INTEGER,
    profile_id INTEGER,
    body_fat_percent REAL,
    weight_sync TEXT NOT NULL,
    body_fat_sync TEXT NOT NULL,
    weight_point TEXT,
    body_fat_point TEXT,
    sync_error TEXT
);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute(SCHEMA)
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def add(self, reading: Reading) -> Reading:
        with self._lock:
            cursor = self._db.execute(
                """
                INSERT INTO readings (
                    address, model, weight_kg, measured_at, impedance_ohm, impedance_high_ohm,
                    heart_rate_bpm, profile_id, body_fat_percent, weight_sync, body_fat_sync,
                    weight_point, body_fat_point, sync_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    reading.address,
                    reading.model,
                    reading.weight_kg,
                    reading.measured_at.isoformat(),
                    reading.impedance_ohm,
                    reading.impedance_high_ohm,
                    reading.heart_rate_bpm,
                    reading.profile_id,
                    reading.body_fat_percent,
                    reading.weight_sync,
                    reading.body_fat_sync,
                    reading.weight_point,
                    reading.body_fat_point,
                    reading.sync_error,
                ),
            )
            self._db.commit()
            reading.id = int(cursor.lastrowid)
        return reading

    def update_sync(self, reading: Reading) -> None:
        if reading.id is None:
            raise ValueError("reading has no id")
        with self._lock:
            self._db.execute(
                """
                UPDATE readings
                SET weight_sync = ?, body_fat_sync = ?, weight_point = ?, body_fat_point = ?, sync_error = ?
                WHERE id = ?
                """,
                (
                    reading.weight_sync,
                    reading.body_fat_sync,
                    reading.weight_point,
                    reading.body_fat_point,
                    reading.sync_error,
                    reading.id,
                ),
            )
            self._db.commit()

    def pending(self) -> list[Reading]:
        with self._lock:
            rows = self._db.execute(
                """
                SELECT * FROM readings
                WHERE weight_sync = 'pending' OR body_fat_sync = 'pending'
                ORDER BY id
                """
            ).fetchall()
        return [_from_row(row) for row in rows]

    def recent(self, limit: int = 30) -> list[Reading]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM readings ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_from_row(row) for row in rows]

    def last_synced_weight(self) -> float | None:
        with self._lock:
            row = self._db.execute(
                "SELECT weight_kg FROM readings WHERE weight_sync = 'synced' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return None if row is None else float(row["weight_kg"])


def _from_row(row: sqlite3.Row) -> Reading:
    return Reading(
        id=int(row["id"]),
        address=row["address"],
        model=row["model"],
        weight_kg=float(row["weight_kg"]),
        measured_at=datetime.fromisoformat(row["measured_at"]),
        impedance_ohm=row["impedance_ohm"],
        impedance_high_ohm=row["impedance_high_ohm"],
        heart_rate_bpm=row["heart_rate_bpm"],
        profile_id=row["profile_id"],
        body_fat_percent=row["body_fat_percent"],
        weight_sync=row["weight_sync"],
        body_fat_sync=row["body_fat_sync"],
        weight_point=row["weight_point"],
        body_fat_point=row["body_fat_point"],
        sync_error=row["sync_error"],
    )
