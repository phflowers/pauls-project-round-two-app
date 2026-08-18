"""Domain objects. Plain dataclasses so they serialise cleanly to SQLite/JSON."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

# Item lifecycle. `queued` means a work order exists but no walkthrough yet.
STATUS_DISCOVERED = "discovered"
STATUS_QUEUED = "queued"
STATUS_ANALYZED = "analyzed"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
STATUSES = (
    STATUS_DISCOVERED,
    STATUS_QUEUED,
    STATUS_ANALYZED,
    STATUS_FAILED,
    STATUS_SKIPPED,
)


def utcnow() -> str:
    """ISO-8601 UTC timestamp, used verbatim as a sortable SQLite string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Source:
    """Something to keep checking: a channel, a handle, or the manual inbox."""

    platform: str
    #: ``channel`` (YouTube channel id), ``handle`` (Instagram/TikTok), ``inbox``.
    kind: str
    #: Channel id, handle, or ``inbox`` for manually added URLs.
    ref: str
    label: str = ""
    enabled: bool = True
    added_at: str = field(default_factory=utcnow)
    last_checked_at: Optional[str] = None

    @property
    def id(self) -> str:
        return f"{self.platform}:{self.kind}:{self.ref}"


@dataclass
class ContentItem:
    """One video in the library, keyed by ``platform:content_id``."""

    key: str
    platform: str
    content_id: str
    url: str
    form: str = "unknown"
    title: str = ""
    author: str = ""
    published_at: Optional[str] = None
    duration_seconds: Optional[float] = None
    source_id: Optional[str] = None
    status: str = STATUS_DISCOVERED
    discovered_at: str = field(default_factory=utcnow)
    note: str = ""


@dataclass
class Analysis:
    """A walkthrough of one item, however it was produced."""

    key: str
    analyzer: str
    markdown: str
    analyzed_at: str = field(default_factory=utcnow)
    duration_seconds: Optional[float] = None
    cover_path: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Beat:
    """One scene/segment of a walkthrough."""

    index: int
    label: str = ""
    start: Optional[float] = None
    end: Optional[float] = None
    description: str = ""
    spoken: str = ""
    on_screen_text: list[str] = field(default_factory=list)

    @property
    def duration(self) -> Optional[float]:
        if self.start is None or self.end is None:
            return None
        return round(self.end - self.start, 2)


@dataclass
class Lesson:
    """What we actually learned from an item — the reusable part."""

    key: str
    hook_text: str = ""
    hook_type: str = "unclassified"
    thesis: str = ""
    cta: str = ""
    cta_type: str = "none"
    beats: list[Beat] = field(default_factory=list)
    on_screen_text: list[str] = field(default_factory=list)
    tactics: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    summary: list[str] = field(default_factory=list)
    distilled_at: str = field(default_factory=utcnow)

    @property
    def beat_count(self) -> int:
        return len(self.beats)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "Lesson":
        """Rebuild a lesson, restoring nested beats as dataclasses."""
        data = dict(payload)
        beats = [Beat(**beat) for beat in data.pop("beats", [])]
        known = {field_name for field_name in cls.__dataclass_fields__ if field_name != "beats"}
        return cls(beats=beats, **{k: v for k, v in data.items() if k in known})
