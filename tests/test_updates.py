"""Update notice rules (update-notice capability): PRF-28..33, PRF-35."""

from pathlib import Path

import pytest

from chattersyn.services.updates import (
    Release,
    install_method,
    notice_text,
    parse_version,
    pick_release,
)


def _release(tag, *, draft=False, prerelease=None):
    return {"tag_name": tag, "draft": draft,
            "prerelease": "rc" in tag if prerelease is None else prerelease,
            "html_url": f"https://github.com/smitht06/red-chattersyn/releases/tag/{tag}"}


def test_parse_version_orders_candidates_before_finals():
    assert parse_version("v0.10.13") == parse_version("0.10.13")
    assert parse_version("0.10.13rc1") < parse_version("0.10.13rc2") < parse_version("0.10.13")
    assert parse_version("0.10.12") < parse_version("0.10.13rc1")
    assert parse_version("0.11.0") > parse_version("0.10.99")
    for bad in ("nightly", "", "v1", "1.2.x", "1.2.3beta1"):
        assert parse_version(bad) is None


def test_stable_build_ignores_release_candidates():
    """PRF-28."""
    assert pick_release([_release("v0.10.13rc1"), _release("v0.10.12")], "0.10.12") is None


def test_candidate_sees_the_next_candidate():
    """PRF-29."""
    picked = pick_release([_release("v0.10.13rc2"), _release("v0.10.13rc1")], "0.10.13rc1")
    assert picked == Release(
        "0.10.13rc2", "https://github.com/smitht06/red-chattersyn/releases/tag/v0.10.13rc2")


def test_candidate_sees_the_final_release():
    """PRF-30."""
    picked = pick_release([_release("v0.10.13"), _release("v0.10.13rc2")], "0.10.13rc2")
    assert picked is not None and picked.version == "0.10.13"


def test_already_updated():
    """PRF-35."""
    assert pick_release([_release("v0.10.13")], "0.10.13") is None
    assert pick_release([_release("v0.10.13")], "0.10.14") is None


def test_newest_counting_release_wins():
    picked = pick_release([_release("v0.10.13"), _release("v0.11.0"), _release("v0.10.14")],
                          "0.10.12")
    assert picked is not None and picked.version == "0.11.0"


@pytest.mark.parametrize("answer", [
    {"message": "API rate limit exceeded"},          # a dict, not a list
    [{"name": "no tag"}],                             # entries without tag_name
    [_release("nightly")],                            # not a version
    [_release("v0.10.13", draft=True)],               # drafts never count
    [None, 5, "v0.10.13"],                            # junk entries
    [{"tag_name": "v0.10.13", "html_url": 7}],        # odd url
])
def test_malformed_answers_are_skipped(answer):
    """Review Focus 3: never raises, never announces garbage."""
    assert pick_release(answer, "0.10.12") is None


def test_notice_texts():
    """PRF-31, PRF-32, PRF-33."""
    assert notice_text("0.10.13", "download") == "ChatterSyn 0.10.13 is available"
    assert notice_text("0.10.13", "apt") == (
        "ChatterSyn 0.10.13 is available — sudo apt update && sudo apt upgrade")
    assert notice_text("0.10.13", "homebrew") == (
        "ChatterSyn 0.10.13 is available — brew upgrade --cask chattersyn")


def test_install_method(tmp_path):
    assert install_method(executable=Path("/opt/chattersyn/chattersyn"), is_macos=False) == "apt"
    cask = tmp_path / "Caskroom" / "chattersyn"
    cask.mkdir(parents=True)
    assert install_method(executable=Path("/Applications/chattersyn.app/Contents/MacOS/chattersyn"),
                          is_macos=True, caskroom=cask) == "homebrew"
    assert install_method(executable=Path("/Applications/chattersyn.app/Contents/MacOS/chattersyn"),
                          is_macos=True, caskroom=tmp_path / "missing") == "download"
    assert install_method(executable=Path("C:/Users/me/chattersyn/chattersyn.exe"),
                          is_macos=False) == "download"
    # the cask folder only counts on macOS
    assert install_method(executable=Path("/usr/bin/python3"), is_macos=False,
                          caskroom=cask) == "download"
