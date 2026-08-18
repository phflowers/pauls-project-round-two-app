"""Finding new content for each watched source.

YouTube channels expose a public Atom feed, so they are polled directly with no
API key and no quota. Instagram has no equivalent, so those sources emit a work
order for a Claude session to fulfil with ``vidiq_ig_profile_reels``.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Optional

from .config import Config
from .models import ContentItem, Source, utcnow
from .urls import ContentRef, content_key, parse

YOUTUBE_FEED = "https://www.youtube.com/feeds/videos.xml"
FEED_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}
_CHANNEL_ID_RE = re.compile(r'"(?:channelId|externalId)"\s*:\s*"(UC[A-Za-z0-9_-]{22})"')
FEED_TIMEOUT = 30


@dataclass
class DiscoveryResult:
    """What one source produced on one pass."""

    source_id: str
    items: list[ContentItem] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    detail: str = ""

    @property
    def count(self) -> int:
        return len(self.items)


def _requests():
    try:
        import requests
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(
            "discovery needs `requests` (pip install -r requirements.txt)"
        ) from exc
    return requests


# -- YouTube ---------------------------------------------------------------
def feed_url(source: Source) -> str:
    param = "playlist_id" if source.kind == "playlist" else "channel_id"
    return f"{YOUTUBE_FEED}?{param}={source.ref}"


def parse_youtube_feed(xml_text: str, source_id: Optional[str] = None) -> list[ContentItem]:
    """Parse a YouTube Atom feed into items. Pure function — no network."""
    root = ET.fromstring(xml_text)
    items: list[ContentItem] = []
    for entry in root.findall("atom:entry", FEED_NS):
        video_id = entry.findtext("yt:videoId", default="", namespaces=FEED_NS).strip()
        if not video_id:
            continue
        title = (entry.findtext("atom:title", default="", namespaces=FEED_NS) or "").strip()
        published = (entry.findtext("atom:published", default="", namespaces=FEED_NS) or "").strip()
        author = (
            entry.findtext("atom:author/atom:name", default="", namespaces=FEED_NS) or ""
        ).strip()
        items.append(
            ContentItem(
                key=content_key("youtube", video_id),
                platform="youtube",
                content_id=video_id,
                url=f"https://www.youtube.com/watch?v={video_id}",
                form="unknown",  # the feed does not distinguish Shorts
                title=title,
                author=author,
                published_at=published or None,
                source_id=source_id,
            )
        )
    return items


def resolve_youtube_handle(handle: str) -> str:
    """Turn ``@handle`` into a ``UC...`` channel id by reading the channel page."""
    requests = _requests()
    handle = handle if handle.startswith("@") else f"@{handle}"
    response = requests.get(
        f"https://www.youtube.com/{handle}",
        timeout=FEED_TIMEOUT,
        headers={"User-Agent": "Mozilla/5.0 (compatible; watchtower/0.1)"},
    )
    response.raise_for_status()
    match = _CHANNEL_ID_RE.search(response.text)
    if not match:
        raise ValueError(f"could not resolve a channel id for {handle}")
    return match.group(1)


def discover_youtube(source: Source, config: Config) -> DiscoveryResult:
    requests = _requests()
    response = requests.get(
        feed_url(source),
        timeout=FEED_TIMEOUT,
        headers={"User-Agent": "Mozilla/5.0 (compatible; watchtower/0.1)"},
    )
    if response.status_code >= 400:
        return DiscoveryResult(
            source.id, detail=f"feed request failed [{response.status_code}]"
        )
    items = parse_youtube_feed(response.text, source.id)
    return DiscoveryResult(source.id, items=items, detail=f"{len(items)} entries in feed")


# -- Instagram / TikTok ----------------------------------------------------
def source_order_path(config: Config, source: Source) -> "Any":
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", source.id)
    return config.queue_dir / f"source_{safe}.json"


def discover_via_agent(source: Source, config: Config) -> DiscoveryResult:
    """Emit a work order asking a Claude session to list the handle's recent posts."""
    tool = "vidiq_ig_profile_reels" if source.platform == "instagram" else "vidiq_channel_videos"
    order = {
        "source_id": source.id,
        "platform": source.platform,
        "tool": tool,
        "arguments": {"handle": source.ref.lstrip("@")},
        "created_at": utcnow(),
        "instructions": (
            "Call the tool, then register each returned item with "
            "`python -m watchtower add-url <url> --source " + source.id + "`. "
            "Instagram results give shortcodes: build "
            "https://www.instagram.com/reel/<shortcode>/ before adding."
        ),
    }
    config.queue_dir.mkdir(parents=True, exist_ok=True)
    path = source_order_path(config, source)
    path.write_text(json.dumps(order, indent=2, ensure_ascii=False), encoding="utf-8")
    return DiscoveryResult(
        source.id,
        pending=[str(path)],
        detail=f"work order written for {tool} -> {path}",
    )


def discover(source: Source, config: Config) -> DiscoveryResult:
    """Dispatch one source to the right discovery strategy."""
    if source.kind == "inbox":
        return DiscoveryResult(source.id, detail="inbox is filled by `add-url`")
    if source.platform == "youtube" and source.kind in {"channel", "playlist"}:
        return discover_youtube(source, config)
    if source.platform in {"instagram", "tiktok"}:
        return discover_via_agent(source, config)
    return DiscoveryResult(source.id, detail=f"no discovery strategy for {source.id}")


def item_from_url(url: str, source_id: Optional[str] = None, **meta: Any) -> ContentItem:
    """Build a de-duplicated :class:`ContentItem` from any supported URL."""
    ref: ContentRef = parse(url)
    return ContentItem(
        key=ref.key,
        platform=ref.platform,
        content_id=ref.content_id,
        url=ref.url,
        form=ref.form,
        title=str(meta.get("title", "")),
        author=str(meta.get("author") or ref.author or ""),
        published_at=meta.get("published_at"),
        duration_seconds=meta.get("duration_seconds"),
        source_id=source_id,
    )
