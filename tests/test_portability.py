import json

import pytest

from watchtower.discovery import item_from_url
from watchtower.models import Analysis, Lesson, Source
from watchtower.pipeline import ingest_walkthrough, playbook
from watchtower.portability import (
    SCHEMA_VERSION,
    IncompatibleSnapshot,
    export_library,
    import_library,
    read_snapshot,
    write_snapshot,
)
from watchtower.store import Store


@pytest.fixture
def seeded(store, config, reel_markdown):
    store.upsert_source(Source("instagram", "handle", "bradautomates", "Brad"))
    store.add_item(item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/"))
    ingest_walkthrough(
        store, config, key="instagram:Db1USzsMNnZ", markdown=reel_markdown, duration_seconds=66.08
    )
    return store


def test_export_carries_every_layer(seeded):
    payload = export_library(seeded)
    assert payload["schema"] == SCHEMA_VERSION
    assert len(payload["items"]) == 1
    assert len(payload["analyses"]) == 1
    assert len(payload["lessons"]) == 1
    assert payload["lessons"][0]["hook_type"] == "contrarian"
    assert payload["analyses"][0]["markdown"].startswith("### Scene 1")


def test_snapshot_is_json_serialisable_and_sorted(seeded, tmp_path):
    path = write_snapshot(seeded, tmp_path / "library.json")
    payload = read_snapshot(path)
    keys = [item["key"] for item in payload["items"]]
    assert keys == sorted(keys)
    json.dumps(payload)  # no dataclasses left behind


def test_a_fresh_machine_recovers_the_whole_library(seeded, tmp_path, config):
    snapshot = read_snapshot(write_snapshot(seeded, tmp_path / "library.json"))

    with Store(tmp_path / "other.db") as other:
        report = import_library(other, snapshot)
        assert (report.items, report.analyses, report.lessons) == (1, 1, 1)

        lesson = other.get_lesson("instagram:Db1USzsMNnZ")
        assert lesson.beat_count == 7
        assert lesson.beats[0].on_screen_text == ["Create any Claude Code Agent from YouTube"]
        assert other.get_analysis("instagram:Db1USzsMNnZ").markdown.startswith("### Scene 1")
        assert playbook(other)["hook_types"] == {"contrarian": 1}


def test_import_writes_walkthrough_files_when_asked(seeded, tmp_path):
    snapshot = read_snapshot(write_snapshot(seeded, tmp_path / "library.json"))
    analyses_dir = tmp_path / "analyses"
    with Store(tmp_path / "other.db") as other:
        import_library(other, snapshot, analyses_dir=analyses_dir)
    assert (analyses_dir / "instagram_Db1USzsMNnZ.md").read_text().startswith("### Scene 1")


def test_reimporting_is_a_safe_no_op(seeded, tmp_path):
    snapshot = read_snapshot(write_snapshot(seeded, tmp_path / "library.json"))
    with Store(tmp_path / "other.db") as other:
        import_library(other, snapshot)
        second = import_library(other, snapshot)
    assert (second.items, second.analyses, second.lessons) == (0, 0, 0)
    assert second.skipped == 3


def test_import_does_not_clobber_local_work_by_default(seeded, tmp_path, config):
    snapshot = read_snapshot(write_snapshot(seeded, tmp_path / "library.json"))
    with Store(tmp_path / "other.db") as other:
        other.add_item(item_from_url("https://www.instagram.com/reel/Db1USzsMNnZ/"))
        other.save_analysis(
            Analysis(key="instagram:Db1USzsMNnZ", analyzer="local", markdown="### Scene 1: mine")
        )
        import_library(other, snapshot)
        assert other.get_analysis("instagram:Db1USzsMNnZ").markdown == "### Scene 1: mine"

        import_library(other, snapshot, replace=True)
        assert "Introduction & Hook" in other.get_analysis("instagram:Db1USzsMNnZ").markdown


def test_orphaned_records_are_reported_not_silently_dropped(store):
    payload = {
        "schema": SCHEMA_VERSION,
        "items": [],
        "analyses": [{"key": "youtube:zzzzzzzzzzz", "analyzer": "vidiq", "markdown": "x",
                      "analyzed_at": "2026-01-01T00:00:00+00:00", "duration_seconds": None,
                      "cover_path": None, "raw": {}}],
        "lessons": [{"key": "youtube:zzzzzzzzzzz"}],
    }
    report = import_library(store, payload)
    assert report.analyses == 0 and report.lessons == 0
    assert len(report.notes) == 2


def test_a_newer_schema_is_refused_loudly(store):
    with pytest.raises(IncompatibleSnapshot, match="newer"):
        import_library(store, {"schema": SCHEMA_VERSION + 1})
    with pytest.raises(IncompatibleSnapshot, match="no schema"):
        import_library(store, {})


def test_unknown_fields_in_a_snapshot_are_ignored(store):
    payload = {
        "schema": SCHEMA_VERSION,
        "sources": [{"platform": "youtube", "kind": "channel", "ref": "UC1",
                     "id": "youtube:channel:UC1", "future_field": "?"}],
        "items": [{"key": "youtube:dQw4w9WgXcQ", "platform": "youtube",
                   "content_id": "dQw4w9WgXcQ", "url": "u", "invented": 1}],
    }
    report = import_library(store, payload)
    assert report.items == 1 and report.sources == 1


def test_lesson_from_dict_round_trips_beats():
    lesson = Lesson(key="k", hook_type="listicle")
    assert Lesson.from_dict(lesson.to_dict()).hook_type == "listicle"
