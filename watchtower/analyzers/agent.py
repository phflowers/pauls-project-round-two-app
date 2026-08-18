"""Hand the watching off to a Claude session that holds the vidIQ MCP tools.

This is the lane that reaches Instagram. vidIQ fetches and analyses the media on
its own infrastructure and returns a scene-by-scene walkthrough, so the machine
running Watchtower never needs to reach instagram.com itself.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from ..config import Config
from ..models import ContentItem, utcnow
from ..prompts import AGENT_WORK_ORDER_INSTRUCTIONS
from ..urls import is_short_form, ContentRef
from . import STATUS_PENDING, AnalyzerResult

#: vidIQ splits watching by runtime, and rejects the wrong tool for the form.
SHORT_FORM_TOOL = "vidiq_watch_shortform_content"
LONG_FORM_TOOL = "vidiq_video_watch"

_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]")


def order_filename(key: str) -> str:
    """Filesystem-safe name for a work order, e.g. ``instagram_Db1USzsMNnZ.json``."""
    return _UNSAFE.sub("_", key) + ".json"


def choose_tool(item: ContentItem) -> tuple[str, dict[str, Any]]:
    """Pick the vidIQ tool and arguments appropriate to the item."""
    ref = ContentRef(item.platform, item.content_id, item.url, item.form)
    if is_short_form(ref, item.duration_seconds):
        return SHORT_FORM_TOOL, {"url": item.url}
    if item.platform == "youtube":
        return LONG_FORM_TOOL, {"video": item.content_id}
    # Long-form Instagram/TikTok has no vidIQ long-form tool; short-form still
    # accepts it and will report if the runtime is out of range.
    return SHORT_FORM_TOOL, {"url": item.url}


class AgentAnalyzer:
    """Writes a work order and reports ``pending``."""

    name = "agent"

    def __init__(self, config: Config) -> None:
        self.config = config

    def supports(self, item: ContentItem) -> bool:
        return item.platform in {"instagram", "youtube", "tiktok"}

    def order_path(self, key: str) -> Path:
        return self.config.queue_dir / order_filename(key)

    def analyze(self, item: ContentItem) -> AnalyzerResult:
        tool, arguments = choose_tool(item)
        order = {
            "key": item.key,
            "platform": item.platform,
            "url": item.url,
            "form": item.form,
            "title": item.title,
            "author": item.author,
            "tool": tool,
            "arguments": arguments,
            "poll_with": "vidiq_job_poll",
            "created_at": utcnow(),
            "instructions": AGENT_WORK_ORDER_INSTRUCTIONS,
        }
        self.config.queue_dir.mkdir(parents=True, exist_ok=True)
        path = self.order_path(item.key)
        path.write_text(json.dumps(order, indent=2, ensure_ascii=False), encoding="utf-8")
        return AnalyzerResult(
            status=STATUS_PENDING,
            detail=f"work order written for {tool} -> {path}",
        )

    # -- queue helpers -----------------------------------------------------
    def pending_orders(self) -> list[dict[str, Any]]:
        if not self.config.queue_dir.exists():
            return []
        orders = []
        for path in sorted(self.config.queue_dir.glob("*.json")):
            try:
                orders.append(json.loads(path.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                continue
        return orders

    def clear_order(self, key: str) -> bool:
        path = self.order_path(key)
        if path.exists():
            path.unlink()
            return True
        return False


def parse_vidiq_result(payload: dict[str, Any]) -> tuple[str, Optional[float], Optional[str]]:
    """Pull ``(markdown, duration, cover)`` out of a ``vidiq_job_poll`` payload.

    Accepts either the whole poll response or just its ``result`` object.
    """
    result = payload.get("result", payload)
    if not isinstance(result, dict):
        raise ValueError("vidIQ payload has no result object")
    markdown = result.get("analysisText") or result.get("markdown") or ""
    if not markdown.strip():
        raise ValueError("vidIQ payload contains no analysisText")
    duration = result.get("durationSeconds")
    cover = result.get("coverUrl") or result.get("thumbnailUrl")
    return markdown, (float(duration) if duration is not None else None), cover
