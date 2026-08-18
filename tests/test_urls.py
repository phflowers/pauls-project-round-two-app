import pytest

from watchtower.urls import (
    ContentRef,
    UnsupportedURL,
    content_key,
    detect_platform,
    is_short_form,
    parse,
    split_key,
    strip_tracking,
)


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube"),
        ("https://youtu.be/dQw4w9WgXcQ", "youtube"),
        ("https://www.instagram.com/reel/Db1USzsMNnZ/", "instagram"),
        ("instagram.com/reel/Db1USzsMNnZ/", "instagram"),
        ("https://www.tiktok.com/@a/video/7412345678901234567", "tiktok"),
        ("https://vimeo.com/12345", None),
    ],
)
def test_detect_platform(url, expected):
    assert detect_platform(url) == expected


def test_tracking_params_are_stripped():
    cleaned = strip_tracking(
        "https://www.instagram.com/reel/Db1USzsMNnZ/?igsh=X&igsi=Y&utm_source=z&keep=1"
    )
    assert "igsh" not in cleaned and "utm_source" not in cleaned
    assert "keep=1" in cleaned


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s",
        "https://youtu.be/dQw4w9WgXcQ?si=trackme",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/embed/dQw4w9WgXcQ",
    ],
)
def test_youtube_link_shapes_collapse_to_one_key(url):
    assert parse(url).key == "youtube:dQw4w9WgXcQ"


def test_shorts_url_is_marked_short_form():
    ref = parse("https://www.youtube.com/shorts/dQw4w9WgXcQ")
    assert ref.form == "short" and is_short_form(ref)


@pytest.mark.parametrize(
    "url,author",
    [
        ("https://www.instagram.com/reel/Db1USzsMNnZ/?igsh=abc", None),
        ("https://www.instagram.com/reels/Db1USzsMNnZ/", None),
        ("https://www.instagram.com/bradautomates/reel/Db1USzsMNnZ/", "bradautomates"),
    ],
)
def test_instagram_reel_variants(url, author):
    ref = parse(url)
    assert ref.key == "instagram:Db1USzsMNnZ"
    assert ref.url == "https://www.instagram.com/reel/Db1USzsMNnZ/"
    assert ref.form == "short"
    assert ref.author == author


def test_instagram_photo_post_is_not_short_form():
    ref = parse("https://www.instagram.com/p/Db1USzsMNnZ/")
    assert ref.form == "unknown"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/bradautomates/",
        "https://www.youtube.com/@somechannel",
        "https://vm.tiktok.com/ZMabcdef/",
        "https://example.com/video/1",
        "https://www.youtube.com/watch?v=tooshort",
    ],
)
def test_unwatchable_urls_raise(url):
    with pytest.raises(UnsupportedURL):
        parse(url)


def test_key_round_trip():
    assert split_key(content_key("youtube", "dQw4w9WgXcQ")) == ("youtube", "dQw4w9WgXcQ")
    with pytest.raises(ValueError):
        split_key("nocolon")


def test_duration_breaks_the_tie_for_unknown_form():
    ref = ContentRef("youtube", "x" * 11, "u", "unknown")
    assert is_short_form(ref, duration_seconds=45) is True
    assert is_short_form(ref, duration_seconds=600) is False
