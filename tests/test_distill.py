from watchtower.distill import (
    build_playbook,
    classify_cta,
    classify_hook,
    detect_tactics,
    distill,
    extract_topics,
    parse_timestamp,
    parse_walkthrough,
)
from watchtower.models import Lesson


def test_parse_timestamp_forms():
    assert parse_timestamp("00:11") == 11
    assert parse_timestamp("01:05") == 65
    assert parse_timestamp("1:02:03") == 3723
    assert parse_timestamp("nonsense") is None


def test_parses_every_scene_of_the_real_reel(reel_markdown):
    beats, summary, fields = parse_walkthrough(reel_markdown)
    assert [beat.index for beat in beats] == [1, 2, 3, 4, 5, 6, 7]
    assert beats[0].start == 0 and beats[0].end == 11
    assert beats[0].label == "Introduction & Hook"
    assert beats[0].spoken.startswith("Most people don't realize")
    assert beats[0].on_screen_text == ["Create any Claude Code Agent from YouTube"]
    assert beats[-1].end == 65
    assert len(summary) == 3
    assert "thesis" in fields


def test_en_dash_and_hyphen_ranges_both_parse():
    for dash in ("-", "–", "—"):
        beats, _, _ = parse_walkthrough(f"### Scene 1: X\n**(00:02{dash}00:09):** something\n")
        assert beats[0].start == 2 and beats[0].end == 9


def test_multiple_on_screen_texts_split_on_quotes():
    beats, _, _ = parse_walkthrough(
        '### Scene 1: X\n**(00:00-00:05):** shot\n- **On-screen text:** "One, with a comma", "Two"\n'
    )
    assert beats[0].on_screen_text == ["One, with a comma", "Two"]


def test_empty_markdown_yields_nothing():
    beats, summary, fields = parse_walkthrough("")
    assert beats == [] and summary == [] and fields == {}


def test_lesson_from_the_real_reel(reel_markdown):
    lesson = distill("instagram:Db1USzsMNnZ", reel_markdown)
    assert lesson.beat_count == 7
    assert lesson.hook_type == "contrarian"
    assert lesson.cta_type == "comment-gate"
    assert "Claude Code agents" in lesson.thesis
    assert {"jump-cuts", "screen-capture-demo", "talking-head"} <= set(lesson.tactics)
    assert "claude" in lesson.topics
    assert len(lesson.on_screen_text) == 14


def test_lesson_survives_a_json_round_trip(reel_markdown):
    import json

    lesson = distill("instagram:Db1USzsMNnZ", reel_markdown)
    revived = json.loads(lesson.to_json())
    assert revived["beats"][0]["label"] == "Introduction & Hook"
    assert revived["hook_type"] == "contrarian"


import pytest


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Most people don't realize you can do this", "contrarian"),
        ("Nobody talks about this trick", "contrarian"),
        ("Why is your engagement dropping?", "question"),
        ("Here are the three systems you need", "listicle"),
        ("3 ways to edit faster", "listicle"),
        ("How to build an agent in ten minutes", "tutorial-promise"),
        ("I built a marketing agent last week", "personal-result"),
        ("You can automate this today", "direct-address"),
        ("This is a camera.", "statement"),
        ("", "unclassified"),
    ],
)
def test_hook_classification(text, expected):
    assert classify_hook(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("just comment YouTube and I'll send it", "comment-gate"),
        ("DM me the word AGENT", "dm-gate"),
        ("link in bio for the template", "link-out"),
        ("subscribe for more", "subscribe"),
        ("save this for later", "save-share"),
        ("join the free newsletter", "signup"),
        ("thanks for watching", "none"),
    ],
)
def test_cta_classification(text, expected):
    assert classify_cta(text) == expected


def test_tactics_are_deduplicated_and_sorted():
    tactics = detect_tactics("jump cut here. Another jump cut. Captions on screen.")
    assert tactics == sorted(set(tactics))
    assert "jump-cuts" in tactics


def test_topics_favour_domain_terms_over_filler():
    topics = extract_topics(["the the the claude agent runs the workflow"], limit=3)
    assert "claude" in topics and "the" not in topics


def test_playbook_aggregates_across_lessons():
    lessons = [
        Lesson(key="a", hook_type="contrarian", cta_type="comment-gate", tactics=["jump-cuts"],
               topics=["claude"], hook_text="one two three"),
        Lesson(key="b", hook_type="contrarian", cta_type="link-out", tactics=["jump-cuts", "b-roll"],
               topics=["claude", "gemini"], hook_text="one two"),
    ]
    book = build_playbook(lessons)
    assert book["lessons"] == 2
    assert book["hook_types"] == {"contrarian": 2}
    assert book["tactics"]["jump-cuts"] == 2
    assert book["topics"]["claude"] == 2
    assert book["avg_hook_words"] == 2.5
    assert book["examples"]["contrarian"] == "one two three"


def test_empty_playbook_is_well_formed():
    book = build_playbook([])
    assert book["lessons"] == 0 and book["hook_types"] == {} and book["avg_beats"] == 0.0
