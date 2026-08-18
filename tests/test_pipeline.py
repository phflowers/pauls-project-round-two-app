import json

import pytest

from watchtower.analyzers import STATUS_COMPLETED, STATUS_FAILED, AnalyzerResult, get_analyzer
from watchtower.analyzers.agent import AgentAnalyzer, choose_tool, order_filename, parse_vidiq_result
from watchtower.discovery import item_from_url, parse_youtube_feed
from watchtower.models import STATUS_FAILED as ITEM_FAILED
from watchtower.models import STATUS_QUEUED, Analysis, ContentItem, Source
from watchtower.pipeline import analyze, distill_pending, ingest_walkthrough, playbook, run_cycle
from watchtower.store import Store

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns="http://www.w3.org/2005/Atom">
  <entry><yt:videoId>dQw4w9WgXcQ</yt:videoId><title>First</title>
    <author><name>Chan</name></author><published>2026-08-01T10:00:00+00:00</published></entry>
  <entry><yt:videoId>abcdefghijk</yt:videoId><title>Second</title>
    <author><name>Chan</name></author><published>2026-08-02T10:00:00+00:00</published></entry>
  <entry><title>Malformed, no id</title></entry>
</feed>"""


def test_feed_parser_skips_entries_without_a_video_id():
    items = parse_youtube_feed(FEED, "youtube:channel:UC1")
    assert [item.key for item in items] == ["youtube:dQw4w9WgXcQ", "youtube:abcdefghijk"]
    assert items[0].title == "First" and items[0].author == "Chan"
    assert items[0].source_id == "youtube:channel:UC1"


def test_item_from_url_normalises_and_carries_metadata():
    item = item_from_url(
        "https://youtu.be/dQw4w9WgXcQ?si=x", source_id="s", title="T", duration_seconds=61
    )
    assert item.key == "youtube:dQw4w9WgXcQ"
    assert item.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert item.title == "T" and item.duration_seconds == 61


@pytest.mark.parametrize(
    "platform,form,duration,expected_tool",
    [
        ("instagram", "short", None, "vidiq_watch_shortform_content"),
        ("youtube", "short", None, "vidiq_watch_shortform_content"),
        ("youtube", "long", None, "vidiq_video_watch"),
        ("youtube", "unknown", 45, "vidiq_watch_shortform_content"),
        ("youtube", "unknown", 900, "vidiq_video_watch"),
    ],
)
def test_agent_picks_the_right_vidiq_tool(platform, form, duration, expected_tool):
    item = ContentItem(
        key=f"{platform}:x", platform=platform, content_id="x", url="u",
        form=form, duration_seconds=duration,
    )
    tool, args = choose_tool(item)
    assert tool == expected_tool
    assert "url" in args or "video" in args


def test_order_filename_is_filesystem_safe():
    assert order_filename("instagram:Db1USzsMNnZ") == "instagram_Db1USzsMNnZ.json"


def test_agent_analyze_writes_a_readable_work_order(config):
    item = item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/")
    analyzer = AgentAnalyzer(config)
    result = analyzer.analyze(item)
    assert result.status == "pending"
    order = json.loads(analyzer.order_path(item.key).read_text())
    assert order["tool"] == "vidiq_watch_shortform_content"
    assert order["arguments"]["url"] == "https://www.instagram.com/reel/Db1USzsMNnZ/"
    assert analyzer.pending_orders()[0]["key"] == item.key


def test_parse_vidiq_result_accepts_wrapped_and_bare_payloads():
    bare = {"analysisText": "### Scene 1: X", "durationSeconds": 12.5}
    assert parse_vidiq_result(bare) == ("### Scene 1: X", 12.5, None)
    assert parse_vidiq_result({"result": bare})[1] == 12.5


def test_parse_vidiq_result_rejects_empty_analysis():
    with pytest.raises(ValueError):
        parse_vidiq_result({"result": {"analysisText": "   "}})


def test_analyze_marks_items_queued_and_pipeline_counts_them(store, config):
    store.add_item(item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/"))
    report = analyze(store, config)
    assert report.pending == 1 and report.analyzed == 0
    assert store.get_item("instagram:Db1USzsMNnZ").status == STATUS_QUEUED


def test_analyze_respects_the_limit(store, config):
    for code in ("Db1USzsMNnZ", "Ab2VTzsMNnA", "Cc3WUzsMNnB"):
        store.add_item(item_from_url(f"https://www.instagram.com/reel/{code}/"))
    report = analyze(store, config, limit=2)
    assert report.pending == 2


def test_analyzer_exception_marks_the_item_failed(store, config, monkeypatch):
    store.add_item(item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/"))

    def boom(self, item):
        raise RuntimeError("backend on fire")

    monkeypatch.setattr(AgentAnalyzer, "analyze", boom)
    report = analyze(store, config)
    assert report.failed == 1
    assert store.get_item("instagram:Db1USzsMNnZ").status == ITEM_FAILED


def test_ingest_records_analysis_lesson_file_and_clears_the_order(store, config, reel_markdown):
    item = item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/")
    store.add_item(item)
    AgentAnalyzer(config).analyze(item)
    assert AgentAnalyzer(config).pending_orders()

    lesson = ingest_walkthrough(
        store, config, key=item.key, markdown=reel_markdown, duration_seconds=66.08
    )
    assert lesson.beat_count == 7 and lesson.hook_type == "contrarian"
    assert store.get_item(item.key).duration_seconds == pytest.approx(66.08)
    assert (config.analyses_dir / "instagram_Db1USzsMNnZ.md").exists()
    assert AgentAnalyzer(config).pending_orders() == []


def test_ingest_rejects_unknown_keys_and_empty_markdown(store, config, reel_markdown):
    with pytest.raises(KeyError):
        ingest_walkthrough(store, config, key="youtube:missingkey1", markdown=reel_markdown)
    store.add_item(item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/"))
    with pytest.raises(ValueError):
        ingest_walkthrough(store, config, key="instagram:Db1USzsMNnZ", markdown="   ")


def test_ingest_is_idempotent(store, config, reel_markdown):
    store.add_item(item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/"))
    for _ in range(2):
        ingest_walkthrough(store, config, key="instagram:Db1USzsMNnZ", markdown=reel_markdown)
    assert store.stats()["analyses"] == 1 and store.stats()["lessons"] == 1


def test_distill_pending_only_processes_the_backlog(store, config, reel_markdown):
    store.add_item(item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/"))
    store.save_analysis(Analysis(key="instagram:Db1USzsMNnZ", analyzer="vidiq", markdown=reel_markdown))
    assert distill_pending(store, config).distilled == 1
    assert distill_pending(store, config).distilled == 0


def test_run_cycle_survives_a_broken_source(store, config, monkeypatch):
    store.upsert_source(Source("youtube", "channel", "UC1"))
    import watchtower.pipeline as pipeline

    monkeypatch.setattr(pipeline, "discover_source", lambda s, c: (_ for _ in ()).throw(OSError("no net")))
    report = run_cycle(store, config)
    assert report.discovered == 0
    assert any("no net" in message for message in report.messages)


def test_instagram_source_discovery_writes_a_work_order(store, config):
    from watchtower.discovery import discover

    result = discover(Source("instagram", "handle", "bradautomates"), config)
    assert result.pending
    order = json.loads(open(result.pending[0]).read())
    assert order["tool"] == "vidiq_ig_profile_reels"
    assert order["arguments"]["handle"] == "bradautomates"


def test_playbook_reflects_the_library(store, config, reel_markdown):
    store.add_item(item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/"))
    ingest_walkthrough(store, config, key="instagram:Db1USzsMNnZ", markdown=reel_markdown)
    book = playbook(store)
    assert book["lessons"] == 1 and book["hook_types"] == {"contrarian": 1}


def test_unknown_analyzer_name_is_rejected(config):
    with pytest.raises(ValueError, match="unknown analyzer"):
        get_analyzer("nope", config)


def test_gemini_without_a_key_fails_with_guidance(config):
    analyzer = get_analyzer("gemini", config)
    item = item_from_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert analyzer.supports(item) is False
    result = analyzer.analyze(item)
    assert result.status == STATUS_FAILED and "GEMINI_API_KEY" in result.detail
