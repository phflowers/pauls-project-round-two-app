"""Pluggable "watch this video" backends.

Three lanes exist because no single one covers both platforms cheaply:

``agent``
    Writes a work order to the queue for a Claude session to fulfil with the
    vidIQ MCP tools. vidIQ fetches and analyses server-side, so it reaches
    Instagram from a network that cannot.
``gemini``
    Calls the Gemini API directly. YouTube URLs are ingested natively with no
    download; other platforms need the media file on disk first.
``manual``
    Accepts a walkthrough pasted or piped in by a human. Always available.

All three return the same :class:`AnalyzerResult` and produce markdown in the
same scene-by-scene shape, so :mod:`watchtower.distill` is backend-agnostic.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from ..config import Config
from ..models import Analysis, ContentItem

STATUS_COMPLETED = "completed"
STATUS_PENDING = "pending"
STATUS_FAILED = "failed"


@dataclass
class AnalyzerResult:
    """Outcome of one analysis attempt.

    ``pending`` is a first-class result, not an error: the agent lane hands work
    off to a Claude session and the item is picked up on a later pass.
    """

    status: str
    analysis: Optional[Analysis] = None
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status == STATUS_COMPLETED


class Analyzer(Protocol):
    name: str

    def supports(self, item: ContentItem) -> bool: ...

    def analyze(self, item: ContentItem) -> AnalyzerResult: ...


def get_analyzer(name: str, config: Config) -> Analyzer:
    """Resolve an analyzer by name, raising a helpful error for typos."""
    from .agent import AgentAnalyzer
    from .gemini import GeminiAnalyzer
    from .manual import ManualAnalyzer

    registry = {
        "agent": AgentAnalyzer,
        "gemini": GeminiAnalyzer,
        "manual": ManualAnalyzer,
    }
    try:
        return registry[name](config)
    except KeyError:
        raise ValueError(
            f"unknown analyzer {name!r}; choose one of {', '.join(sorted(registry))}"
        ) from None


AVAILABLE = ("agent", "gemini", "manual")

__all__ = [
    "Analyzer",
    "AnalyzerResult",
    "AVAILABLE",
    "STATUS_COMPLETED",
    "STATUS_FAILED",
    "STATUS_PENDING",
    "get_analyzer",
]
