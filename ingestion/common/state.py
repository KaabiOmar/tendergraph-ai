"""État persistant des collecteurs : dernier hash vu par avis, dernière date collectée.

SQLite local dans `data/lake/_state/` : suffisant pour un collecteur unique en
prototype. Le hash permet de n'émettre un événement que pour un avis nouveau
(`tender.published`) ou modifié (`tender.updated`).
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Literal

Change = Literal["new", "changed", "unchanged"]


class CollectorState:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS seen (
                tender_uid TEXT PRIMARY KEY,
                content_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cursor (
                source TEXT PRIMARY KEY,
                last_day TEXT NOT NULL
            );
            """
        )

    def classify(self, tender_uid: str, content_hash: str) -> Change:
        row = self._db.execute(
            "SELECT content_hash FROM seen WHERE tender_uid = ?", (tender_uid,)
        ).fetchone()
        if row is None:
            return "new"
        return "unchanged" if row[0] == content_hash else "changed"

    def remember(self, tender_uid: str, content_hash: str) -> None:
        self._db.execute(
            "INSERT INTO seen(tender_uid, content_hash) VALUES (?, ?) "
            "ON CONFLICT(tender_uid) DO UPDATE SET content_hash = excluded.content_hash",
            (tender_uid, content_hash),
        )
        self._db.commit()

    def last_day(self, source: str) -> date | None:
        row = self._db.execute("SELECT last_day FROM cursor WHERE source = ?", (source,)).fetchone()
        return date.fromisoformat(row[0]) if row else None

    def set_last_day(self, source: str, day: date) -> None:
        current = self.last_day(source)
        if current is not None and current >= day:
            return
        self._db.execute(
            "INSERT INTO cursor(source, last_day) VALUES (?, ?) "
            "ON CONFLICT(source) DO UPDATE SET last_day = excluded.last_day",
            (source, day.isoformat()),
        )
        self._db.commit()

    def close(self) -> None:
        self._db.close()
