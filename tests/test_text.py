"""Text utilities: UTF-16 index math, emotes tag parsing, URL detection."""

import pytest

from chattersyn.core.text import (
    contains_url,
    emote_tokens,
    parse_emotes_tag,
    truncate_codepoints,
    utf16_len,
    utf16_range_to_py,
)


def test_utf16_len():
    assert utf16_len("abc") == 3
    assert utf16_len("a😀b") == 4  # astral char = surrogate pair


def test_utf16_range_bmp():
    assert utf16_range_to_py("hello world", 0, 5) == (0, 5)
    assert utf16_range_to_py("hello world", 6, 11) == (6, 11)


def test_utf16_range_astral():
    s = "a😀bc"
    # UTF-16 units: a=0, 😀=1..2 (surrogate pair), b=3, c=4
    assert utf16_range_to_py(s, 1, 3) == (1, 2)  # the emoji
    assert utf16_range_to_py(s, 3, 4) == (2, 3)  # 'b'


@pytest.mark.parametrize("text, tag, spans", [
    pytest.param("hi Kappa there", "25:3-7", [("25", 3, 8)], id="ascii"),
    # tag units count the 8-unit ACTION prefix too: Kappa is units 14-18
    pytest.param("\x01ACTION waves Kappa\x01", "25:14-18", [("25", 14, 19)], id="action"),
    # 😀 is two UTF-16 units, so Kappa's units 3-7 are Python indices 2-7
    pytest.param("😀 Kappa", "25:3-7", [("25", 2, 7)], id="astral"),
    pytest.param("LUL and Kappa", "1:0-2/2:8-12", [("1", 0, 3), ("2", 8, 13)], id="multiple"),
])
def test_parse_emotes_tag(text, tag, spans):
    assert parse_emotes_tag(text, tag) == spans


def test_truncate_codepoints():
    assert truncate_codepoints("12345", 3) == "123"
    assert truncate_codepoints("123", 5) == "123"


def test_contains_url():
    assert contains_url("check https://example.com/a")
    assert contains_url("visit www.google.com now")
    assert not contains_url("plain text")


def test_emote_tokens():
    assert emote_tokens("KEKW, LUL") == ["KEKW,", "KEKW", "LUL"]
    assert emote_tokens(":) hi") == [":)", "hi"]
