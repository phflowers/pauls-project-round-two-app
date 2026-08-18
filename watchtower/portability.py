"""Move a library between machines.

The SQLite file is generated state and stays out of git; this module renders the
same content as one diffable JSON document so a library can be committed, pulled
on another machine, and merged back in without losing what was already learned.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import __version__
from .models import Analysis, ContentItem, Lesson, Source, utcnow
from .store import Store

SCHEMA_VERSION = 1


class IncompatibleSnapshot(ValueError):
    """Raised when a snapshot was written by a newer, unreadable schema."""


@dataclass
class ImportReport:
    """What an import actually changed — nothing is silently overwritten."""

    sources: int = 0
    items: int = 0
    analyses: int = 0
    lessons: int = 0
    skipped: int = 0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def export_library(store: Store) -> dict[str, Any]:
    """Render the whole library as a plain, sorted, JSON-safe document."""
    items = sorted(store.list_items(), key=lambda item: item.key)
    analyses = [store.get_analysis(item.key) for item in items]
    lessons = [store.get_lesson(item.key) for item in items]
    return {
        "schema": SCHEMA_VERSION,
        "watchtower_version": __version__,
        "exported_at": utcnow(),
        "sources": [asdict(source) | {"id": source.id} for source in store.list_sources()],
        "items": [asdict(item) for item in items],
        "analyses": [asdict(analysis) for analysis in analyses if analysis is not None],
        "lessons": [lesson.to_dict() for lesson in lessons if lesson is not None],
    }


def write_snapshot(store: Store, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = export_library(store)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def import_library(
    store: Store,
    payload: dict[str, Any],
    replace: bool = False,
    analyses_dir: Optional[Path] = None,
) -> ImportReport:
    """Merge a snapshot into ``store``.

    New keys are always added. Existing keys are left alone unless ``replace``
    is set, so pulling a teammate's snapshot never destroys local work by
    default.
    """
    schema = payload.get("schema")
    if schema is None:
        raise IncompatibleSnapshot("snapshot has no schema version")
    if schema > SCHEMA_VERSION:
        raise IncompatibleSnapshot(
            f"snapshot schema {schema} is newer than this build understands ({SCHEMA_VERSION})"
        )

    report = ImportReport()

    for raw in payload.get("sources", []):
        data = {k: v for k, v in raw.items() if k in Source.__dataclass_fields__}
        store.upsert_source(Source(**data))
        report.sources += 1

    existing = {item.key for item in store.list_items()}
    for raw in payload.get("items", []):
        data = {k: v for k, v in raw.items() if k in ContentItem.__dataclass_fields__}
        item = ContentItem(**data)
        if item.key in existing and not replace:
            report.skipped += 1
            continue
        if store.add_item(item):
            report.items += 1
        else:
            report.skipped += 1

    known = {item.key for item in store.list_items()}
    for raw in payload.get("analyses", []):
        data = {k: v for k, v in raw.items() if k in Analysis.__dataclass_fields__}
        analysis = Analysis(**data)
        if analysis.key not in known:
            report.notes.append(f"{analysis.key}: analysis has no matching item, skipped")
            continue
        if store.get_analysis(analysis.key) is not None and not replace:
            report.skipped += 1
            continue
        store.save_analysis(analysis)
        report.analyses += 1
        if analyses_dir is not None:
            analyses_dir.mkdir(parents=True, exist_ok=True)
            (analyses_dir / f"{analysis.key.replace(':', '_')}.md").write_text(
                analysis.markdown, encoding="utf-8"
            )

    for raw in payload.get("lessons", []):
        lesson = Lesson.from_dict(raw)
        if lesson.key not in known:
            report.notes.append(f"{lesson.key}: lesson has no matching item, skipped")
            continue
        if store.get_lesson(lesson.key) is not None and not replace:
            report.skipped += 1
            continue
        store.save_lesson(lesson)
        report.lessons += 1

    return report


def read_snapshot(path: Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))
