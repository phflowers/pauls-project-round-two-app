"""Analyzer of last resort: a walkthrough supplied by a human."""

from __future__ import annotations

from ..config import Config
from ..models import ContentItem
from . import STATUS_PENDING, AnalyzerResult


class ManualAnalyzer:
    """Never analyses anything itself — it just parks the item as pending."""

    name = "manual"

    def __init__(self, config: Config) -> None:
        self.config = config

    def supports(self, item: ContentItem) -> bool:
        return True

    def analyze(self, item: ContentItem) -> AnalyzerResult:
        return AnalyzerResult(
            status=STATUS_PENDING,
            detail=(
                f"awaiting a manual walkthrough; ingest with "
                f"`python -m watchtower ingest --key {item.key} "
                f"--analyzer manual --markdown-file <path>`"
            ),
        )
