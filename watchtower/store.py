"""SQLite persistence. Stdlib only — the library is a single portable file."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

from .models import (
    STATUS_ANALYZED,
    STATUS_DISCOVERED,
    Analysis,
    Beat,
    ContentItem,
    Lesson,
    Source,
    utcnow,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id              TEXT PRIMARY KEY,
    platform        TEXT NOT NULL,
    kind            TEXT NOT NULL,
    ref             TEXT NOT NULL,
    label           TEXT NOT NULL DEFAULT '',
    enabled         INTEGER NOT NULL DEFAULT 1,
    added_at        TEXT NOT NULL,
    last_checked_at TEXT
);

CREATE TABLE IF NOT EXISTS items (
    key              TEXT PRIMARY KEY,
    platform         TEXT NOT NULL,
    content_id       TEXT NOT NULL,
    url              TEXT NOT NULL,
    form             TEXT NOT NULL DEFAULT 'unknown',
    title            TEXT NOT NULL DEFAULT '',
    author           TEXT NOT NULL DEFAULT '',
    published_at     TEXT,
    duration_seconds REAL,
    source_id        TEXT,
    status           TEXT NOT NULL DEFAULT 'discovered',
    discovered_at    TEXT NOT NULL,
    note             TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS items_status ON items(status);
CREATE INDEX IF NOT EXISTS items_platform ON items(platform);

CREATE TABLE IF NOT EXISTS analyses (
    key              TEXT PRIMARY KEY REFERENCES items(key) ON DELETE CASCADE,
    analyzer         TEXT NOT NULL,
    markdown         TEXT NOT NULL,
    analyzed_at      TEXT NOT NULL,
    duration_seconds REAL,
    cover_path       TEXT,
    raw              TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS lessons (
    key           TEXT PRIMARY KEY REFERENCES items(key) ON DELETE CASCADE,
    payload       TEXT NOT NULL,
    distilled_at  TEXT NOT NULL
);
"""


class Store:
    """Thin, explicit data-access layer. No ORM, no magic."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    # -- sources -----------------------------------------------------------
    def upsert_source(self, source: Source) -> Source:
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO sources (id, platform, kind, ref, label, enabled, added_at, last_checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    label = excluded.label,
                    enabled = excluded.enabled
                """,
                (
                    source.id,
                    source.platform,
                    source.kind,
                    source.ref,
                    source.label,
                    int(source.enabled),
                    source.added_at,
                    source.last_checked_at,
                ),
            )
        return source

    def list_sources(self, enabled_only: bool = False) -> list[Source]:
        sql = "SELECT * FROM sources"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY platform, ref"
        return [_row_to_source(row) for row in self._conn.execute(sql)]

    def remove_source(self, source_id: str) -> bool:
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        return cur.rowcount > 0

    def mark_source_checked(self, source_id: str, when: Optional[str] = None) -> None:
        with self._tx() as conn:
            conn.execute(
                "UPDATE sources SET last_checked_at = ? WHERE id = ?",
                (when or utcnow(), source_id),
            )

    # -- items -------------------------------------------------------------
    def add_item(self, item: ContentItem) -> bool:
        """Insert if new. Returns ``True`` when the item was actually new."""
        with self._tx() as conn:
            cur = conn.execute(
                """
                INSERT INTO items (key, platform, content_id, url, form, title, author,
                                   published_at, duration_seconds, source_id, status,
                                   discovered_at, note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (
                    item.key,
                    item.platform,
                    item.content_id,
                    item.url,
                    item.form,
                    item.title,
                    item.author,
                    item.published_at,
                    item.duration_seconds,
                    item.source_id,
                    item.status,
                    item.discovered_at,
                    item.note,
                ),
            )
        return cur.rowcount > 0

    def get_item(self, key: str) -> Optional[ContentItem]:
        row = self._conn.execute("SELECT * FROM items WHERE key = ?", (key,)).fetchone()
        return _row_to_item(row) if row else None

    def list_items(
        self,
        status: Optional[str] = None,
        platform: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> list[ContentItem]:
        sql = "SELECT * FROM items"
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if platform:
            clauses.append("platform = ?")
            params.append(platform)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY discovered_at DESC, key"
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return [_row_to_item(row) for row in self._conn.execute(sql, params)]

    def set_status(self, key: str, status: str, note: str = "") -> None:
        with self._tx() as conn:
            conn.execute(
                "UPDATE items SET status = ?, note = ? WHERE key = ?", (status, note, key)
            )

    def update_item_meta(self, key: str, **fields: Any) -> None:
        allowed = {"title", "author", "published_at", "duration_seconds", "form", "url"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return
        assignments = ", ".join(f"{name} = ?" for name in updates)
        with self._tx() as conn:
            conn.execute(
                f"UPDATE items SET {assignments} WHERE key = ?",
                (*updates.values(), key),
            )

    # -- analyses ----------------------------------------------------------
    def save_analysis(self, analysis: Analysis) -> None:
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO analyses (key, analyzer, markdown, analyzed_at, duration_seconds, cover_path, raw)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    analyzer = excluded.analyzer,
                    markdown = excluded.markdown,
                    analyzed_at = excluded.analyzed_at,
                    duration_seconds = excluded.duration_seconds,
                    cover_path = excluded.cover_path,
                    raw = excluded.raw
                """,
                (
                    analysis.key,
                    analysis.analyzer,
                    analysis.markdown,
                    analysis.analyzed_at,
                    analysis.duration_seconds,
                    analysis.cover_path,
                    json.dumps(analysis.raw, ensure_ascii=False),
                ),
            )
            conn.execute(
                "UPDATE items SET status = ? WHERE key = ?", (STATUS_ANALYZED, analysis.key)
            )

    def get_analysis(self, key: str) -> Optional[Analysis]:
        row = self._conn.execute("SELECT * FROM analyses WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        return Analysis(
            key=row["key"],
            analyzer=row["analyzer"],
            markdown=row["markdown"],
            analyzed_at=row["analyzed_at"],
            duration_seconds=row["duration_seconds"],
            cover_path=row["cover_path"],
            raw=json.loads(row["raw"] or "{}"),
        )

    def keys_without_lessons(self) -> list[str]:
        rows = self._conn.execute(
            """
            SELECT a.key FROM analyses a
            LEFT JOIN lessons l ON l.key = a.key
            WHERE l.key IS NULL
            ORDER BY a.analyzed_at
            """
        )
        return [row["key"] for row in rows]

    # -- lessons -----------------------------------------------------------
    def save_lesson(self, lesson: Lesson) -> None:
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO lessons (key, payload, distilled_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    payload = excluded.payload,
                    distilled_at = excluded.distilled_at
                """,
                (lesson.key, lesson.to_json(), lesson.distilled_at),
            )

    def get_lesson(self, key: str) -> Optional[Lesson]:
        row = self._conn.execute("SELECT * FROM lessons WHERE key = ?", (key,)).fetchone()
        return _payload_to_lesson(row["payload"]) if row else None

    def list_lessons(self, limit: Optional[int] = None) -> list[Lesson]:
        sql = "SELECT payload FROM lessons ORDER BY distilled_at DESC"
        params: list[Any] = []
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return [_payload_to_lesson(row["payload"]) for row in self._conn.execute(sql, params)]

    # -- reporting ---------------------------------------------------------
    def counts_by_status(self) -> dict[str, int]:
        rows = self._conn.execute("SELECT status, COUNT(*) n FROM items GROUP BY status")
        return {row["status"]: row["n"] for row in rows}

    def counts_by_platform(self) -> dict[str, int]:
        rows = self._conn.execute("SELECT platform, COUNT(*) n FROM items GROUP BY platform")
        return {row["platform"]: row["n"] for row in rows}

    def stats(self) -> dict[str, Any]:
        lessons = self._conn.execute("SELECT COUNT(*) n FROM lessons").fetchone()["n"]
        analyses = self._conn.execute("SELECT COUNT(*) n FROM analyses").fetchone()["n"]
        return {
            "items": sum(self.counts_by_status().values()),
            "analyses": analyses,
            "lessons": lessons,
            "sources": len(self.list_sources()),
            "by_status": self.counts_by_status(),
            "by_platform": self.counts_by_platform(),
        }


# -- row mappers -----------------------------------------------------------
def _row_to_source(row: sqlite3.Row) -> Source:
    return Source(
        platform=row["platform"],
        kind=row["kind"],
        ref=row["ref"],
        label=row["label"],
        enabled=bool(row["enabled"]),
        added_at=row["added_at"],
        last_checked_at=row["last_checked_at"],
    )


def _row_to_item(row: sqlite3.Row) -> ContentItem:
    return ContentItem(
        key=row["key"],
        platform=row["platform"],
        content_id=row["content_id"],
        url=row["url"],
        form=row["form"],
        title=row["title"],
        author=row["author"],
        published_at=row["published_at"],
        duration_seconds=row["duration_seconds"],
        source_id=row["source_id"],
        status=row["status"],
        discovered_at=row["discovered_at"],
        note=row["note"],
    )


def _payload_to_lesson(payload: str) -> Lesson:
    data = json.loads(payload)
    beats = [Beat(**beat) for beat in data.pop("beats", [])]
    return Lesson(beats=beats, **data)


def bulk_add(store: Store, items: Iterable[ContentItem]) -> list[ContentItem]:
    """Add many items, returning only the ones that were new."""
    return [item for item in items if store.add_item(item)]
