"""``python -m watchtower <command>`` — the operator interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .analyzers import AVAILABLE, get_analyzer
from .analyzers.agent import AgentAnalyzer, parse_vidiq_result
from .config import Config
from .discovery import item_from_url, resolve_youtube_handle
from .models import Source
from .portability import (
    IncompatibleSnapshot,
    import_library,
    read_snapshot,
    write_snapshot,
)
from .pipeline import (
    analyze,
    discover,
    distill_pending,
    ingest_walkthrough,
    playbook,
    run_cycle,
)
from .store import Store
from .urls import UnsupportedURL


def _config(args: argparse.Namespace) -> Config:
    config = Config.from_env(root=Path(args.home) if args.home else None)
    if getattr(args, "analyzer", None):
        config = Config(
            root=config.root,
            gemini_api_key=config.gemini_api_key,
            gemini_model=config.gemini_model,
            analyzer=args.analyzer,
            batch_size=config.batch_size,
        )
    return config.ensure_dirs()


def _emit(payload: object, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    else:
        print(payload)


# -- commands --------------------------------------------------------------
def cmd_init(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        store.upsert_source(Source("any", "inbox", "inbox", "Manually added URLs"))
        print(f"library ready at {config.root}")
        print(f"  db      {config.db_path}")
        print(f"  queue   {config.queue_dir}")
        print(f"  analyses{config.analyses_dir}")
    return 0


def cmd_add_source(args: argparse.Namespace) -> int:
    config = _config(args)
    ref = args.ref
    if args.platform == "youtube" and args.kind == "channel" and not ref.startswith("UC"):
        try:
            ref = resolve_youtube_handle(ref)
            print(f"resolved {args.ref} -> {ref}")
        except Exception as exc:
            print(f"could not resolve {args.ref}: {exc}", file=sys.stderr)
            return 1
    source = Source(args.platform, args.kind, ref, args.label or args.ref)
    with Store(config.db_path) as store:
        store.upsert_source(source)
    print(f"watching {source.id}")
    return 0


def cmd_sources(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        sources = store.list_sources()
    if args.json:
        _emit([s.__dict__ | {"id": s.id} for s in sources], True)
        return 0
    if not sources:
        print("no sources yet — add one with `add-source`")
        return 0
    for source in sources:
        flag = " " if source.enabled else "-"
        print(f"{flag} {source.id:<48} last checked: {source.last_checked_at or 'never'}")
    return 0


def cmd_remove_source(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        removed = store.remove_source(args.source_id)
    print("removed" if removed else "no such source")
    return 0 if removed else 1


def cmd_add_url(args: argparse.Namespace) -> int:
    config = _config(args)
    added, skipped = 0, 0
    with Store(config.db_path) as store:
        for url in args.urls:
            try:
                item = item_from_url(url, source_id=args.source, title=args.title or "")
            except UnsupportedURL as exc:
                print(f"skipped: {exc}", file=sys.stderr)
                skipped += 1
                continue
            if store.add_item(item):
                added += 1
                print(f"added {item.key}  {item.url}")
            else:
                skipped += 1
                print(f"already tracked {item.key}")
    print(f"{added} added, {skipped} skipped")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        report = discover(store, config)
    _emit(report.as_dict() if args.json else _format_report(report), args.json)
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        report = analyze(store, config, limit=args.limit, analyzer_name=args.analyzer)
    _emit(report.as_dict() if args.json else _format_report(report), args.json)
    return 0


def cmd_distill(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        report = distill_pending(store, config)
    _emit(report.as_dict() if args.json else _format_report(report), args.json)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        report = run_cycle(store, config, limit=args.limit, analyzer_name=args.analyzer)
    _emit(report.as_dict() if args.json else _format_report(report), args.json)
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    """Record a walkthrough produced elsewhere (vidIQ, Gemini, a human)."""
    config = _config(args)
    raw: dict = {}
    duration: Optional[float] = args.duration
    cover: Optional[str] = args.cover

    if args.vidiq_json:
        payload = json.loads(Path(args.vidiq_json).read_text(encoding="utf-8"))
        markdown, parsed_duration, parsed_cover = parse_vidiq_result(payload)
        duration = duration if duration is not None else parsed_duration
        cover = cover or parsed_cover
        raw = payload.get("result", payload)
    elif args.markdown_file:
        markdown = Path(args.markdown_file).read_text(encoding="utf-8")
    else:
        markdown = sys.stdin.read()

    key = args.key or raw.get("platform", "") and f"{raw['platform']}:{raw.get('contentId','')}"
    if not key:
        print("--key is required (or pass --vidiq-json carrying platform/contentId)", file=sys.stderr)
        return 2

    with Store(config.db_path) as store:
        try:
            lesson = ingest_walkthrough(
                store,
                config,
                key=key,
                markdown=markdown,
                analyzer=args.analyzer_label,
                duration_seconds=duration,
                cover_path=cover,
                raw=raw,
            )
        except (KeyError, ValueError) as exc:
            print(f"ingest failed: {exc}", file=sys.stderr)
            return 1
    print(
        f"ingested {key}: {lesson.beat_count} beats, {lesson.hook_type} hook, "
        f"{lesson.cta_type} CTA, tactics={', '.join(lesson.tactics) or 'none'}"
    )
    return 0


def cmd_queue(args: argparse.Namespace) -> int:
    """Show work orders waiting for a Claude session."""
    config = _config(args)
    orders = AgentAnalyzer(config).pending_orders()
    if args.json:
        _emit(orders, True)
        return 0
    if not orders:
        print("queue is empty")
        return 0
    for order in orders:
        target = order.get("key") or order.get("source_id")
        print(f"{target:<40} {order['tool']}({json.dumps(order['arguments'])})")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        stats = store.stats()
        stats["queue"] = len(AgentAnalyzer(config).pending_orders())
        stats["root"] = str(config.root)
        stats["analyzer"] = config.analyzer
    _emit(stats, True)
    return 0


def cmd_playbook(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        book = playbook(store)
    if args.json:
        _emit(book, True)
        return 0
    if not book["lessons"]:
        print("no lessons yet")
        return 0
    print(f"{book['lessons']} lesson(s) | avg {book['avg_beats']} beats | "
          f"avg hook {book['avg_hook_words']} words")
    for title, data in (
        ("hooks", book["hook_types"]),
        ("CTAs", book["cta_types"]),
        ("tactics", book["tactics"]),
        ("topics", book["topics"]),
    ):
        print(f"\n{title}:")
        for name, count in data.items():
            print(f"  {count:>3}  {name}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    config = _config(args)
    with Store(config.db_path) as store:
        lesson = store.get_lesson(args.key)
        analysis = store.get_analysis(args.key)
    if args.markdown:
        print(analysis.markdown if analysis else "no walkthrough recorded")
        return 0 if analysis else 1
    if lesson is None:
        print("no lesson recorded", file=sys.stderr)
        return 1
    print(lesson.to_json())
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    """List Gemini models the configured key can actually use."""
    config = _config(args)
    analyzer = get_analyzer("gemini", config)
    try:
        for name in analyzer.list_models():
            marker = "*" if name == config.gemini_model else " "
            print(f"{marker} {name}")
    except Exception as exc:
        print(f"{exc}", file=sys.stderr)
        return 1
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    """Write the whole library to one diffable JSON file."""
    config = _config(args)
    with Store(config.db_path) as store:
        path = write_snapshot(store, Path(args.out))
        stats = store.stats()
    print(
        f"exported {stats['items']} item(s), {stats['analyses']} walkthrough(s), "
        f"{stats['lessons']} lesson(s) -> {path}"
    )
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    """Merge a snapshot written by `export` on another machine."""
    config = _config(args)
    try:
        payload = read_snapshot(Path(args.snapshot))
    except FileNotFoundError:
        print(f"no such snapshot: {args.snapshot}", file=sys.stderr)
        return 1
    with Store(config.db_path) as store:
        try:
            report = import_library(
                store, payload, replace=args.replace, analyses_dir=config.analyses_dir
            )
        except IncompatibleSnapshot as exc:
            print(f"cannot import: {exc}", file=sys.stderr)
            return 1
    if args.json:
        _emit(report.as_dict(), True)
        return 0
    print(
        f"imported {report.items} item(s), {report.analyses} walkthrough(s), "
        f"{report.lessons} lesson(s), {report.sources} source(s); {report.skipped} skipped"
    )
    for note in report.notes:
        print(f"  {note}")
    return 0


def _format_report(report) -> str:
    lines = [
        f"discovered={report.discovered} analyzed={report.analyzed} "
        f"pending={report.pending} failed={report.failed} distilled={report.distilled}"
    ]
    lines.extend(f"  {message}" for message in report.messages)
    return "\n".join(lines)


# -- parser ----------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="watchtower",
        description="Continuously watch, ingest and learn from Instagram and YouTube video.",
    )
    parser.add_argument("--version", action="version", version=f"watchtower {__version__}")
    parser.add_argument("--home", help="library root (default $WATCHTOWER_HOME or ./data/watchtower)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the library").set_defaults(func=cmd_init)

    add_source = sub.add_parser("add-source", help="watch a channel or handle")
    add_source.add_argument("platform", choices=["youtube", "instagram", "tiktok"])
    add_source.add_argument("kind", choices=["channel", "playlist", "handle", "inbox"])
    add_source.add_argument("ref", help="UC… channel id, @handle, or playlist id")
    add_source.add_argument("--label", default="")
    add_source.set_defaults(func=cmd_add_source)

    sources = sub.add_parser("sources", help="list watched sources")
    sources.set_defaults(func=cmd_sources)

    remove = sub.add_parser("remove-source", help="stop watching a source")
    remove.add_argument("source_id")
    remove.set_defaults(func=cmd_remove_source)

    add_url = sub.add_parser("add-url", help="track one or more video URLs")
    add_url.add_argument("urls", nargs="+")
    add_url.add_argument("--source", default="any:inbox:inbox")
    add_url.add_argument("--title", default="")
    add_url.set_defaults(func=cmd_add_url)

    for name, func, helptext in (
        ("discover", cmd_discover, "poll every source for new content"),
        ("distill", cmd_distill, "turn walkthroughs into lessons"),
    ):
        node = sub.add_parser(name, help=helptext)
        node.set_defaults(func=func)

    analyze_cmd = sub.add_parser("analyze", help="watch queued items")
    analyze_cmd.add_argument("--limit", type=int)
    analyze_cmd.add_argument("--analyzer", choices=AVAILABLE)
    analyze_cmd.set_defaults(func=cmd_analyze)

    run_cmd = sub.add_parser("run", help="discover + analyze + distill in one pass")
    run_cmd.add_argument("--limit", type=int)
    run_cmd.add_argument("--analyzer", choices=AVAILABLE)
    run_cmd.set_defaults(func=cmd_run)

    ingest = sub.add_parser("ingest", help="record a walkthrough produced elsewhere")
    ingest.add_argument("--key", help="platform:content_id")
    ingest.add_argument("--markdown-file")
    ingest.add_argument("--vidiq-json", help="a saved vidiq_job_poll payload")
    ingest.add_argument("--analyzer-label", default="vidiq", dest="analyzer_label")
    ingest.add_argument("--duration", type=float)
    ingest.add_argument("--cover")
    ingest.set_defaults(func=cmd_ingest)

    queue = sub.add_parser("queue", help="show pending agent work orders")
    queue.set_defaults(func=cmd_queue)

    sub.add_parser("status", help="library counters").set_defaults(func=cmd_status)

    book = sub.add_parser("playbook", help="cross-video patterns learned so far")
    book.set_defaults(func=cmd_playbook)

    show = sub.add_parser("show", help="print one lesson or walkthrough")
    show.add_argument("key")
    show.add_argument("--markdown", action="store_true")
    show.set_defaults(func=cmd_show)

    export = sub.add_parser("export", help="write the library to a portable JSON snapshot")
    export.add_argument("--out", default="data/library.json")
    export.set_defaults(func=cmd_export)

    importer = sub.add_parser("import", help="merge a snapshot from another machine")
    importer.add_argument("snapshot", nargs="?", default="data/library.json")
    importer.add_argument(
        "--replace", action="store_true", help="overwrite entries that already exist locally"
    )
    importer.set_defaults(func=cmd_import)

    sub.add_parser("models", help="list usable Gemini models").set_defaults(func=cmd_models)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "analyzer"):
        args.analyzer = None
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
