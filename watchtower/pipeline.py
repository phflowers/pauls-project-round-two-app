"""The loop: discover -> queue -> analyze -> distill.

Each stage is idempotent and independently runnable, so a scheduled job can call
:func:`run_cycle` while a human calls :func:`ingest_walkthrough` by hand, without
either stepping on the other.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .analyzers import STATUS_COMPLETED, STATUS_PENDING, get_analyzer
from .config import Config
from .discovery import discover as discover_source
from .distill import build_playbook, distill
from .models import (
    STATUS_ANALYZED,
    STATUS_DISCOVERED,
    STATUS_FAILED,
    STATUS_QUEUED,
    Analysis,
    ContentItem,
    Lesson,
)
from .store import Store


@dataclass
class CycleReport:
    """What one pass through the pipeline did."""

    discovered: int = 0
    analyzed: int = 0
    pending: int = 0
    failed: int = 0
    distilled: int = 0
    messages: list[str] = field(default_factory=list)

    def note(self, message: str) -> None:
        self.messages.append(message)

    def as_dict(self) -> dict[str, Any]:
        return {
            "discovered": self.discovered,
            "analyzed": self.analyzed,
            "pending": self.pending,
            "failed": self.failed,
            "distilled": self.distilled,
            "messages": self.messages,
        }


def discover(store: Store, config: Config, report: Optional[CycleReport] = None) -> CycleReport:
    """Poll every enabled source and record anything not already in the library."""
    report = report or CycleReport()
    for source in store.list_sources(enabled_only=True):
        try:
            result = discover_source(source, config)
        except Exception as exc:  # a dead feed must not kill the whole run
            report.note(f"{source.id}: discovery error: {exc}")
            continue
        new = [item for item in result.items if store.add_item(item)]
        report.discovered += len(new)
        store.mark_source_checked(source.id)
        if new or result.pending or result.detail:
            report.note(
                f"{source.id}: {len(new)} new"
                + (f", {len(result.pending)} work order(s)" if result.pending else "")
                + (f" ({result.detail})" if result.detail else "")
            )
    return report


def analyze(
    store: Store,
    config: Config,
    limit: Optional[int] = None,
    analyzer_name: Optional[str] = None,
    report: Optional[CycleReport] = None,
) -> CycleReport:
    """Run the configured analyzer over items that have no walkthrough yet."""
    report = report or CycleReport()
    analyzer = get_analyzer(analyzer_name or config.analyzer, config)
    budget = limit if limit is not None else config.batch_size

    backlog: list[ContentItem] = []
    for status in (STATUS_DISCOVERED, STATUS_QUEUED):
        backlog.extend(store.list_items(status=status))
        if len(backlog) >= budget:
            break

    for item in backlog[:budget]:
        if not analyzer.supports(item):
            report.note(f"{item.key}: {analyzer.name} cannot handle it, left queued")
            store.set_status(item.key, STATUS_QUEUED, f"unsupported by {analyzer.name}")
            report.pending += 1
            continue
        try:
            result = analyzer.analyze(item)
        except Exception as exc:
            store.set_status(item.key, STATUS_FAILED, str(exc)[:400])
            report.failed += 1
            report.note(f"{item.key}: {exc}")
            continue

        if result.status == STATUS_COMPLETED and result.analysis is not None:
            store.save_analysis(result.analysis)
            report.analyzed += 1
            report.note(f"{item.key}: analyzed by {result.analysis.analyzer}")
        elif result.status == STATUS_PENDING:
            store.set_status(item.key, STATUS_QUEUED, result.detail[:400])
            report.pending += 1
            report.note(f"{item.key}: {result.detail}")
        else:
            store.set_status(item.key, STATUS_FAILED, result.detail[:400])
            report.failed += 1
            report.note(f"{item.key}: {result.detail}")
    return report


def distill_pending(
    store: Store, config: Config, report: Optional[CycleReport] = None
) -> CycleReport:
    """Distil every analysis that has no lesson yet."""
    report = report or CycleReport()
    for key in store.keys_without_lessons():
        analysis = store.get_analysis(key)
        if analysis is None:
            continue
        lesson = distill(key, analysis.markdown)
        store.save_lesson(lesson)
        report.distilled += 1
        report.note(f"{key}: {lesson.hook_type} hook, {lesson.beat_count} beats")
    return report


def ingest_walkthrough(
    store: Store,
    config: Config,
    key: str,
    markdown: str,
    analyzer: str = "vidiq",
    duration_seconds: Optional[float] = None,
    cover_path: Optional[str] = None,
    raw: Optional[dict[str, Any]] = None,
) -> Lesson:
    """Record an externally produced walkthrough and immediately distil it.

    This is the bridge used by the agent lane: a Claude session calls the vidIQ
    tools, then pipes the resulting markdown back in here.
    """
    if store.get_item(key) is None:
        raise KeyError(f"{key} is not in the library; add it with `add-url` first")
    if not markdown.strip():
        raise ValueError("refusing to ingest an empty walkthrough")

    analysis = Analysis(
        key=key,
        analyzer=analyzer,
        markdown=markdown,
        duration_seconds=duration_seconds,
        cover_path=cover_path,
        raw=raw or {},
    )
    store.save_analysis(analysis)
    if duration_seconds:
        store.update_item_meta(key, duration_seconds=duration_seconds)

    # Write the markdown alongside the DB so walkthroughs stay greppable/diffable.
    config.analyses_dir.mkdir(parents=True, exist_ok=True)
    (config.analyses_dir / f"{key.replace(':', '_')}.md").write_text(markdown, encoding="utf-8")

    lesson = distill(key, markdown)
    store.save_lesson(lesson)

    # The work order, if any, is now fulfilled.
    from .analyzers.agent import AgentAnalyzer

    AgentAnalyzer(config).clear_order(key)
    return lesson


def run_cycle(
    store: Store,
    config: Config,
    limit: Optional[int] = None,
    analyzer_name: Optional[str] = None,
) -> CycleReport:
    """One full pass, safe to run on a schedule."""
    report = CycleReport()
    discover(store, config, report)
    analyze(store, config, limit=limit, analyzer_name=analyzer_name, report=report)
    distill_pending(store, config, report)
    return report


def playbook(store: Store) -> dict[str, Any]:
    """Cross-video patterns over everything learned so far."""
    return build_playbook(store.list_lessons())
