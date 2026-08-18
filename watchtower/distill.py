"""Turn a markdown walkthrough into a structured :class:`Lesson`.

The parser targets the scene-by-scene format that vidIQ's watch tools emit and
that the Gemini analyzer is prompted to reproduce, so both backends distil into
the same shape:

    ### Scene 1: Introduction & Hook
    **(00:00-00:11):** what is on screen
    - **Spoken:** "..."
    - **On-screen text:** "..."

    ### Summary
    - **Thesis:** ...
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable, Optional

from .models import Beat, Lesson, utcnow

# Timestamp ranges arrive with a hyphen, en dash or em dash depending on backend.
_DASHES = "‐‑‒–—―-"
_SCENE_RE = re.compile(r"^#{2,4}\s*Scene\s*(\d+)\s*[:%s]?\s*(.*)$" % _DASHES, re.I)
_SECTION_RE = re.compile(r"^#{2,4}\s*(Audio|Summary|Overview|Notes)\s*$", re.I)
_TIME_RE = re.compile(
    r"^\*{0,2}\((\d{1,2}:\d{2}(?::\d{2})?)\s*[%s]\s*(\d{1,2}:\d{2}(?::\d{2})?)\)\*{0,2}\s*:?\s*(.*)$"
    % _DASHES
)
_FIELD_RE = re.compile(r"^[-*]\s*\*\*([^*:]+):?\*\*:?\s*(.*)$")
_BULLET_RE = re.compile(r"^[-*]\s+(.*)$")
_QUOTED_RE = re.compile(r"[\"“]([^\"”]{2,})[\"”]")

STOPWORDS = {
    "a","about","actually","all","almost","also","an","and","any","are","as","at","be",
    "because","been","but","by","can","do","don't","for","from","get","go","going","have",
    "how","i","if","in","into","is","it","its","just","like","make","me","most","my","need",
    "not","now","of","on","one","or","out","people","really","right","set","she","so","some",
    "take","that","the","their","them","then","there","these","they","this","to","up","use",
    "using","very","want","was","way","we","what","when","which","who","will","with","you",
    "your","he","him","her","his","они","this'll","here","thing","things","lot","much",
}

#: Domain words worth surfacing as topics even when they appear only once.
SALIENT_TERMS = {
    "agent","agents","ai","api","automation","claude","code","gemini","github","gpt",
    "instagram","llm","marketing","mcp","model","plugin","prompt","reel","reels","repo",
    "script","seo","skill","skills","system","systems","tiktok","transcript","workflow",
    "youtube","editing","editor","thumbnail","hook","retention","analytics","funnel",
}

CTA_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("comment-gate", ("comment ", "comment the word", "drop a comment", "type ")),
    ("dm-gate", ("dm me", "dm the word", "send me a dm", "message me")),
    ("link-out", ("link in bio", "link below", "click the link", "in the description")),
    ("subscribe", ("subscribe", "hit the bell")),
    ("follow", ("follow me", "follow for", "give me a follow")),
    ("save-share", ("save this", "share this", "send this to", "bookmark")),
    ("signup", ("sign up", "join the", "newsletter", "waitlist", "free trial")),
)

TACTIC_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("burned-in-captions", ("caption", "subtitle")),
    ("jump-cuts", ("jump cut", "cut at", "quick cut")),
    ("screen-capture-demo", ("screen recording", "screenshot", "screen capture", "ui card")),
    ("attention-pointers", ("pointing", "arrow", "finger", "highlight")),
    ("talking-head", ("talking directly to the camera", "close-up shot of", "speaker")),
    ("pip-overlay", ("bottom right", "corner overlay", "picture-in-picture", "lower right")),
    ("proof-cards", ("thumbnail card", "pop up", "testimonial", "social proof")),
    ("background-music", ("background music", "background track", "synth", "upbeat")),
    ("text-overlay-hook", ("on-screen text", "title card")),
    ("b-roll", ("b-roll", "stock footage", "cutaway")),
)


def parse_timestamp(value: str) -> Optional[float]:
    """``mm:ss`` or ``hh:mm:ss`` to seconds."""
    parts = value.strip().split(":")
    if not all(part.isdigit() for part in parts) or not 2 <= len(parts) <= 3:
        return None
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return seconds


def _clean(text: str) -> str:
    text = re.sub(r"\*\*|__|`", "", text).strip()
    return re.sub(r"\s+", " ", text)


def _unquote(text: str) -> str:
    match = _QUOTED_RE.search(text)
    return _clean(match.group(1)) if match else _clean(text)


def _split_on_screen(value: str) -> list[str]:
    """``"A", "B"`` or ``A, B`` to ``[A, B]``."""
    quoted = [_clean(match) for match in _QUOTED_RE.findall(value)]
    if quoted:
        return [item for item in quoted if item]
    stripped = _clean(value)
    if not stripped or stripped.lower() in {"none", "n/a", "-"}:
        return []
    return [part.strip() for part in stripped.split(",") if part.strip()]


def parse_walkthrough(markdown: str) -> tuple[list[Beat], list[str], dict[str, str]]:
    """Split a walkthrough into beats, summary bullets and labelled summary fields."""
    beats: list[Beat] = []
    summary_bullets: list[str] = []
    summary_fields: dict[str, str] = {}
    current: Optional[Beat] = None
    section = "scenes"

    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line or set(line) <= {"-", "*", "_"} and len(line) >= 3:
            continue  # blank line or horizontal rule

        scene = _SCENE_RE.match(line)
        if scene:
            section = "scenes"
            current = Beat(index=int(scene.group(1)), label=_clean(scene.group(2)))
            beats.append(current)
            continue

        header = _SECTION_RE.match(line)
        if header:
            section = header.group(1).lower()
            current = None
            continue

        if section in {"summary", "overview", "notes"}:
            field = _FIELD_RE.match(line)
            if field:
                summary_fields[_clean(field.group(1)).lower()] = _clean(field.group(2))
                summary_bullets.append(f"{_clean(field.group(1))}: {_clean(field.group(2))}")
            else:
                bullet = _BULLET_RE.match(line)
                if bullet:
                    summary_bullets.append(_clean(bullet.group(1)))
            continue

        if current is None:
            continue

        timing = _TIME_RE.match(line)
        if timing:
            current.start = parse_timestamp(timing.group(1))
            current.end = parse_timestamp(timing.group(2))
            if timing.group(3):
                current.description = _clean(timing.group(3))
            continue

        field = _FIELD_RE.match(line)
        if field:
            name, value = _clean(field.group(1)).lower(), field.group(2)
            if name.startswith("spoken"):
                current.spoken = _unquote(value)
            elif "screen text" in name or name.startswith("text"):
                current.on_screen_text.extend(_split_on_screen(value))
            elif not current.description and name in {"visual", "description", "shot"}:
                current.description = _clean(value)
            continue

        if not current.description:
            bullet = _BULLET_RE.match(line)
            current.description = _clean(bullet.group(1) if bullet else line)

    return beats, summary_bullets, summary_fields


def classify_hook(text: str) -> str:
    """Bucket an opening line into a reusable hook archetype."""
    lowered = text.lower().strip()
    if not lowered:
        return "unclassified"
    if re.search(r"\b(most people|nobody|no one|everyone(?:'s| is) wrong|stop |don't )", lowered):
        return "contrarian"
    if lowered.endswith("?") or re.match(r"^(what|why|how come|did you|do you|ever wonder)\b", lowered):
        return "question"
    if re.search(r"\b(here are|here's) (the )?(\d+|one|two|three|four|five)\b", lowered) or re.match(
        r"^\d+\s+(ways|steps|things|tips|systems|reasons)", lowered
    ):
        return "listicle"
    if re.match(r"^(how to|the fastest way|the easiest way)\b", lowered):
        return "tutorial-promise"
    if re.search(r"\b(i (built|made|used|spent|tried)|we (built|made))\b", lowered):
        return "personal-result"
    if re.search(r"\b(you can|you need to|you should)\b", lowered):
        return "direct-address"
    return "statement"


def classify_cta(text: str) -> str:
    lowered = text.lower()
    for label, needles in CTA_PATTERNS:
        if any(needle in lowered for needle in needles):
            return label
    return "none"


def detect_tactics(markdown: str) -> list[str]:
    lowered = markdown.lower()
    return sorted(
        {label for label, needles in TACTIC_PATTERNS if any(n in lowered for n in needles)}
    )


def extract_topics(texts: Iterable[str], limit: int = 8) -> list[str]:
    counter: Counter[str] = Counter()
    for text in texts:
        for word in re.findall(r"[a-z][a-z0-9'+.-]{1,}", text.lower()):
            word = word.strip("'.-")
            if len(word) < 3 or word in STOPWORDS:
                continue
            counter[word] += 3 if word in SALIENT_TERMS else 1
    return [word for word, _ in counter.most_common(limit)]


def find_cta(beats: list[Beat], summary_fields: dict[str, str]) -> str:
    """Prefer an explicit summary CTA, else scan the closing beats."""
    for name, value in summary_fields.items():
        if "call to action" in name or name == "cta":
            return value
    for beat in reversed(beats):
        if classify_cta(beat.spoken) != "none":
            return beat.spoken
    return ""


def distill(key: str, markdown: str, extra: Optional[dict[str, Any]] = None) -> Lesson:
    """Build a :class:`Lesson` from one walkthrough."""
    beats, summary_bullets, summary_fields = parse_walkthrough(markdown)
    hook_text = next((beat.spoken for beat in beats if beat.spoken), "")
    if not hook_text and beats:
        hook_text = beats[0].description
    on_screen = [text for beat in beats for text in beat.on_screen_text]
    cta = find_cta(beats, summary_fields)
    thesis = summary_fields.get("thesis") or summary_fields.get("core framework", "")
    if not thesis and summary_bullets:
        thesis = summary_bullets[0]

    topics = extract_topics(
        [beat.spoken for beat in beats] + on_screen + [thesis], limit=8
    )
    lesson = Lesson(
        key=key,
        hook_text=hook_text,
        hook_type=classify_hook(hook_text),
        thesis=thesis,
        cta=cta,
        cta_type=classify_cta(cta),
        beats=beats,
        on_screen_text=on_screen,
        tactics=detect_tactics(markdown),
        topics=topics,
        summary=summary_bullets,
        distilled_at=utcnow(),
    )
    if extra:
        lesson.summary = lesson.summary or [str(extra.get("summary", ""))]
    return lesson


def build_playbook(lessons: list[Lesson]) -> dict[str, Any]:
    """Aggregate many lessons into cross-video patterns — the actual payoff."""
    if not lessons:
        return {
            "lessons": 0,
            "hook_types": {},
            "cta_types": {},
            "tactics": {},
            "topics": {},
            "avg_beats": 0.0,
            "avg_hook_words": 0.0,
            "examples": {},
        }

    hook_types = Counter(lesson.hook_type for lesson in lessons)
    cta_types = Counter(lesson.cta_type for lesson in lessons)
    tactics = Counter(tactic for lesson in lessons for tactic in lesson.tactics)
    topics = Counter(topic for lesson in lessons for topic in lesson.topics)
    beat_counts = [lesson.beat_count for lesson in lessons if lesson.beat_count]
    hook_words = [len(lesson.hook_text.split()) for lesson in lessons if lesson.hook_text]

    examples: dict[str, str] = {}
    for lesson in lessons:
        examples.setdefault(lesson.hook_type, lesson.hook_text)

    return {
        "lessons": len(lessons),
        "hook_types": dict(hook_types.most_common()),
        "cta_types": dict(cta_types.most_common()),
        "tactics": dict(tactics.most_common()),
        "topics": dict(topics.most_common(15)),
        "avg_beats": round(sum(beat_counts) / len(beat_counts), 2) if beat_counts else 0.0,
        "avg_hook_words": round(sum(hook_words) / len(hook_words), 2) if hook_words else 0.0,
        "examples": examples,
    }
