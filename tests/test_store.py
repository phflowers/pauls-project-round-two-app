import pytest

from watchtower.models import (
    STATUS_ANALYZED,
    STATUS_QUEUED,
    Analysis,
    Beat,
    ContentItem,
    Lesson,
    Source,
)
from watchtower.store import Store, bulk_add


def _item(key="youtube:dQw4w9WgXcQ", **kw):
    platform, content_id = key.split(":")
    defaults = dict(
        key=key, platform=platform, content_id=content_id,
        url=f"https://example.com/{content_id}", form="short",
    )
    return ContentItem(**{**defaults, **kw})


def test_source_id_is_composite_and_upsert_is_idempotent(store):
    source = Source("instagram", "handle", "bradautomates", "Brad")
    assert source.id == "instagram:handle:bradautomates"
    store.upsert_source(source)
    store.upsert_source(Source("instagram", "handle", "bradautomates", "Renamed"))
    sources = store.list_sources()
    assert len(sources) == 1 and sources[0].label == "Renamed"


def test_disabled_sources_are_filtered(store):
    store.upsert_source(Source("youtube", "channel", "UC1", enabled=True))
    store.upsert_source(Source("youtube", "channel", "UC2", enabled=False))
    assert len(store.list_sources()) == 2
    assert len(store.list_sources(enabled_only=True)) == 1


def test_adding_the_same_item_twice_is_a_no_op(store):
    assert store.add_item(_item()) is True
    assert store.add_item(_item(title="different title")) is False
    assert store.get_item("youtube:dQw4w9WgXcQ").title == ""


def test_bulk_add_returns_only_new_items(store):
    store.add_item(_item())
    new = bulk_add(store, [_item(), _item(key="youtube:abcdefghijk")])
    assert [item.key for item in new] == ["youtube:abcdefghijk"]


def test_saving_an_analysis_flips_the_item_to_analyzed(store):
    store.add_item(_item())
    store.set_status("youtube:dQw4w9WgXcQ", STATUS_QUEUED)
    store.save_analysis(Analysis(key="youtube:dQw4w9WgXcQ", analyzer="vidiq", markdown="# x"))
    assert store.get_item("youtube:dQw4w9WgXcQ").status == STATUS_ANALYZED


def test_analysis_raw_payload_round_trips(store):
    store.add_item(_item())
    store.save_analysis(
        Analysis(key="youtube:dQw4w9WgXcQ", analyzer="gemini", markdown="# x",
                 raw={"model": "gemini-2.5-flash", "nested": {"a": [1, 2]}})
    )
    assert store.get_analysis("youtube:dQw4w9WgXcQ").raw["nested"]["a"] == [1, 2]


def test_lesson_beats_round_trip_through_json(store):
    store.add_item(_item())
    store.save_lesson(
        Lesson(key="youtube:dQw4w9WgXcQ", hook_type="contrarian",
               beats=[Beat(1, "Hook", 0.0, 11.0, on_screen_text=["hi"])])
    )
    lesson = store.get_lesson("youtube:dQw4w9WgXcQ")
    assert lesson.beats[0].duration == 11.0
    assert lesson.beats[0].on_screen_text == ["hi"]


def test_keys_without_lessons_tracks_the_backlog(store):
    store.add_item(_item())
    store.save_analysis(Analysis(key="youtube:dQw4w9WgXcQ", analyzer="vidiq", markdown="# x"))
    assert store.keys_without_lessons() == ["youtube:dQw4w9WgXcQ"]
    store.save_lesson(Lesson(key="youtube:dQw4w9WgXcQ"))
    assert store.keys_without_lessons() == []


def test_update_item_meta_ignores_unknown_and_none_fields(store):
    store.add_item(_item())
    store.update_item_meta("youtube:dQw4w9WgXcQ", title="T", duration_seconds=None, bogus="x")
    item = store.get_item("youtube:dQw4w9WgXcQ")
    assert item.title == "T" and item.duration_seconds is None


def test_deleting_an_item_cascades_to_analysis_and_lesson(store):
    store.add_item(_item())
    store.save_analysis(Analysis(key="youtube:dQw4w9WgXcQ", analyzer="vidiq", markdown="# x"))
    store.save_lesson(Lesson(key="youtube:dQw4w9WgXcQ"))
    store._conn.execute("DELETE FROM items WHERE key = ?", ("youtube:dQw4w9WgXcQ",))
    store._conn.commit()
    assert store.get_analysis("youtube:dQw4w9WgXcQ") is None
    assert store.get_lesson("youtube:dQw4w9WgXcQ") is None


def test_stats_and_filters(store):
    store.add_item(_item())
    store.add_item(_item(key="instagram:Db1USzsMNnZ"))
    store.set_status("instagram:Db1USzsMNnZ", STATUS_QUEUED)
    assert store.counts_by_platform() == {"youtube": 1, "instagram": 1}
    assert len(store.list_items(platform="instagram")) == 1
    assert len(store.list_items(status=STATUS_QUEUED)) == 1
    assert store.stats()["items"] == 2


def test_removing_a_missing_source_reports_false(store):
    assert store.remove_source("nope:nope:nope") is False


def test_store_reopens_the_same_file(config):
    with Store(config.db_path) as first:
        first.add_item(_item())
    with Store(config.db_path) as second:
        assert second.get_item("youtube:dQw4w9WgXcQ") is not None
