"""Platform detection, URL canonicalisation and stable de-duplication keys.

Every other module identifies a piece of content by :func:`content_key`, so the
same video shared as a Shorts link, a ``youtu.be`` link and a full ``watch?v=``
link collapses to one library entry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, urlparse

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}
TIKTOK_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}

#: Share/attribution parameters that carry no identity and only break dedupe.
TRACKING_PARAMS = {
    "igsh",
    "igshid",
    "igsi",
    "si",
    "feature",
    "app",
    "pp",
    "fbclid",
    "gclid",
    "ref",
    "ref_src",
    "source",
    "img_index",
}

_YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_INSTAGRAM_ID = re.compile(r"^[A-Za-z0-9_-]{5,32}$")
_TIKTOK_ID = re.compile(r"^\d{6,32}$")


class UnsupportedURL(ValueError):
    """Raised when a URL is not recognised as watchable content."""


@dataclass(frozen=True)
class ContentRef:
    """A canonical pointer to one piece of content."""

    platform: str
    content_id: str
    url: str
    #: ``short`` (reel/short), ``long`` (standard video) or ``unknown``.
    form: str = "unknown"
    #: Creator handle when the URL carries one (Instagram/TikTok paths do).
    author: Optional[str] = None

    @property
    def key(self) -> str:
        return content_key(self.platform, self.content_id)


def content_key(platform: str, content_id: str) -> str:
    """Stable primary key for an item, e.g. ``instagram:Db1USzsMNnZ``."""
    return f"{platform}:{content_id}"


def split_key(key: str) -> tuple[str, str]:
    platform, _, content_id = key.partition(":")
    if not platform or not content_id:
        raise ValueError(f"malformed content key: {key!r}")
    return platform, content_id


def strip_tracking(url: str) -> str:
    """Drop known share-tracking query parameters, preserving the rest."""
    parsed = urlparse(url)
    if not parsed.query:
        return url
    kept = [
        (key, value)
        for key, values in parse_qs(parsed.query, keep_blank_values=True).items()
        for value in values
        if key.lower() not in TRACKING_PARAMS and not key.lower().startswith("utm_")
    ]
    query = "&".join(f"{k}={v}" for k, v in kept)
    rebuilt = parsed._replace(query=query, fragment="")
    return rebuilt.geturl()


def detect_platform(url: str) -> Optional[str]:
    host = urlparse(_with_scheme(url)).netloc.lower()
    host = host.split("@")[-1].split(":")[0]
    if host in YOUTUBE_HOSTS:
        return "youtube"
    if host in INSTAGRAM_HOSTS:
        return "instagram"
    if host in TIKTOK_HOSTS:
        return "tiktok"
    return None


def _with_scheme(url: str) -> str:
    url = url.strip()
    if url.startswith("//"):
        return "https:" + url
    if "://" not in url:
        return "https://" + url
    return url


def _segments(path: str) -> list[str]:
    return [segment for segment in path.split("/") if segment]


def parse(url: str) -> ContentRef:
    """Canonicalise ``url`` into a :class:`ContentRef`.

    Raises :class:`UnsupportedURL` when the link is not a single watchable item
    (a profile page, a playlist, an unknown host).
    """
    cleaned = strip_tracking(_with_scheme(url))
    platform = detect_platform(cleaned)
    if platform is None:
        raise UnsupportedURL(f"unrecognised host in {url!r}")
    parsed = urlparse(cleaned)
    segments = _segments(parsed.path)

    if platform == "youtube":
        return _parse_youtube(parsed, segments, url)
    if platform == "instagram":
        return _parse_instagram(segments, url)
    return _parse_tiktok(segments, url)


def _parse_youtube(parsed, segments: list[str], original: str) -> ContentRef:
    host = parsed.netloc.lower()
    video_id: Optional[str] = None
    form = "long"

    if host.endswith("youtu.be"):
        video_id = segments[0] if segments else None
    elif segments and segments[0] == "shorts":
        video_id = segments[1] if len(segments) > 1 else None
        form = "short"
    elif segments and segments[0] in {"embed", "v", "live"}:
        video_id = segments[1] if len(segments) > 1 else None
        form = "short" if segments[0] == "shorts" else "long"
    elif segments and segments[0] == "watch":
        video_id = parse_qs(parsed.query).get("v", [None])[0]

    if not video_id or not _YOUTUBE_ID.match(video_id):
        raise UnsupportedURL(f"no YouTube video id in {original!r}")
    canonical = (
        f"https://www.youtube.com/shorts/{video_id}"
        if form == "short"
        else f"https://www.youtube.com/watch?v={video_id}"
    )
    return ContentRef("youtube", video_id, canonical, form)


def _parse_instagram(segments: list[str], original: str) -> ContentRef:
    author: Optional[str] = None
    # /<handle>/reel/<code>/ is a valid alternative to /reel/<code>/.
    if len(segments) >= 3 and segments[1] in {"reel", "reels", "p", "tv"}:
        author, segments = segments[0], segments[1:]
    if len(segments) < 2 or segments[0] not in {"reel", "reels", "p", "tv"}:
        raise UnsupportedURL(f"not an Instagram post/reel URL: {original!r}")
    kind, code = segments[0], segments[1]
    if not _INSTAGRAM_ID.match(code):
        raise UnsupportedURL(f"malformed Instagram shortcode in {original!r}")
    form = "short" if kind in {"reel", "reels"} else "unknown"
    path = "reel" if form == "short" else "p"
    return ContentRef(
        "instagram", code, f"https://www.instagram.com/{path}/{code}/", form, author
    )


def _parse_tiktok(segments: list[str], original: str) -> ContentRef:
    if len(segments) >= 3 and segments[0].startswith("@") and segments[1] == "video":
        handle, video_id = segments[0], segments[2]
        if not _TIKTOK_ID.match(video_id):
            raise UnsupportedURL(f"malformed TikTok video id in {original!r}")
        return ContentRef(
            "tiktok",
            video_id,
            f"https://www.tiktok.com/{handle}/video/{video_id}",
            "short",
            handle.lstrip("@"),
        )
    raise UnsupportedURL(
        f"TikTok short links are not resolvable offline, pass /@user/video/<id>: {original!r}"
    )


def is_short_form(ref: ContentRef, duration_seconds: Optional[float] = None) -> bool:
    """Short-form heuristic: the URL form wins, duration is the tie-breaker."""
    if ref.form == "short":
        return True
    if ref.form == "long":
        return False
    if duration_seconds is not None:
        return duration_seconds <= 180
    return ref.platform in {"instagram", "tiktok"}
