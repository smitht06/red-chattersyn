"""Check schedule: when a YouTube watch checks next (pure function)."""

import datetime as dt

import pytest

from chattersyn.services.youtube.resolver import ResolveState
from chattersyn.services.youtube.schedule import WatchKind, next_check_at

T = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)
SEC = dt.timedelta(seconds=1)
MIN = dt.timedelta(minutes=1)


def _next(kind=WatchKind.CHANNEL, state=ResolveState.OFFLINE, *, t=T,
          offline_since=None, starts=(), on_screen=True):
    return next_check_at(
        kind, state, last_check=t,
        offline_since=offline_since if offline_since is not None else t,
        scheduled_starts=list(starts), on_screen=on_screen,
    )


MINE, UPCOMING = WatchKind.MINE, ResolveState.UPCOMING


@pytest.mark.parametrize("args, expected", [
    pytest.param(dict(offline_since=T - 10 * MIN), T + 2 * MIN, id="YQB-6-recently-offline"),
    pytest.param(dict(offline_since=T - 31 * MIN), T + 5 * MIN, id="YQB-7-offline-long"),
    pytest.param(dict(state=UPCOMING, offline_since=T - 10 * MIN), T + 2 * MIN,
                 id="YQB-8-upcoming-without-start-recent"),
    pytest.param(dict(state=UPCOMING, offline_since=T - 40 * MIN), T + 5 * MIN,
                 id="YQB-8-upcoming-without-start-long"),
    pytest.param(dict(kind=MINE, offline_since=T - 120 * MIN), T + 120 * SEC,
                 id="YQB-9-stream-tab-offline-long"),
    pytest.param(dict(starts=[T + 2 * 24 * 60 * MIN]), T + 15 * MIN, id="YQB-10-days-ahead"),
    pytest.param(dict(starts=[T + 4 * MIN]), T + 30 * SEC, id="YQB-11-close-to-start"),
    pytest.param(dict(starts=[T - 10 * MIN]), T + 30 * SEC, id="YQB-12-start-late"),
    pytest.param(dict(on_screen=False), T + 15 * MIN, id="YQB-14-15-not-on-screen"),
    pytest.param(dict(kind=WatchKind.VIDEO, state=ResolveState.ENDED, on_screen=False),
                 T + 15 * MIN, id="YQB-14-15-ended-video-not-on-screen"),
    pytest.param(dict(starts=[T + 4 * MIN], on_screen=False), T + 15 * MIN,
                 id="YQB-16-hidden-near-start"),
    pytest.param(dict(kind=MINE, on_screen=False), T + 2 * MIN, id="YQB-19-stream-tab-hidden"),
    pytest.param(dict(kind=MINE, starts=[T + 120 * MIN]), T + 2 * MIN,
                 id="YQB-37-own-scheduled-two-hours"),
    pytest.param(dict(kind=MINE, starts=[T + 4 * MIN]), T + 30 * SEC,
                 id="YQB-38-own-close-to-start"),
    pytest.param(dict(kind=MINE, starts=[T + 6 * MIN]), T + MIN, id="mine-clips-to-5-minute-mark"),
    pytest.param(dict(kind=MINE, starts=[T - 16 * MIN]), T + 2 * MIN,
                 id="mine-grace-ended-back-to-2-minutes"),
    pytest.param(dict(state=ResolveState.NOT_FOUND), T + 15 * MIN, id="YQB-40-channel-not-found"),
    pytest.param(dict(state=ResolveState.NOT_FOUND, on_screen=False), T + 15 * MIN,
                 id="YQB-40-channel-not-found-hidden"),
    pytest.param(dict(starts=[T + 12 * MIN]), T + 7 * MIN, id="YQB-53-5-minute-mark-not-missed"),
])
def test_next_check(args, expected):
    assert _next(**args) == expected


def test_yqb13_never_starts():
    s = T - 16 * MIN
    assert _next(starts=[s]) == T + 2 * MIN
    t = s + 15 * MIN + 31 * MIN
    assert _next(t=t, offline_since=t - 60 * MIN, starts=[s]) == t + 5 * MIN
    # grace end resets "since": 31 min after it -> 5 min, 10 min after -> 2 min
    t2 = s + 15 * MIN + 10 * MIN
    assert _next(t=t2, offline_since=t2 - 60 * MIN, starts=[s]) == t2 + 2 * MIN


def test_yqb36_several_starts():
    got = _next(starts=[T + 2 * 24 * 60 * MIN, T + 180 * MIN])
    assert got == T + 15 * MIN
    # near the 3 h start but far from the 2-day one: the 3 h start rules
    t = T + 175 * MIN
    got = _next(t=t, offline_since=T, starts=[T + 2 * 24 * 60 * MIN, T + 180 * MIN])
    assert got == T + 175 * MIN + 30 * SEC


def test_yqb52_stale_start_ignored():
    got = _next(starts=[T - 2 * 24 * 60 * MIN, T + 180 * MIN],
                offline_since=T - 2 * 24 * 60 * MIN)
    assert got == T + 15 * MIN
    t = T + 176 * MIN
    got = _next(t=t, offline_since=T - 2 * 24 * 60 * MIN,
                starts=[T - 2 * 24 * 60 * MIN, T + 180 * MIN])
    assert got == t + 30 * SEC
