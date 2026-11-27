from dataclasses import replace
from datetime import UTC, date, datetime

from helpers import CAL, make_bars
from test_strategies import FAST_PULLBACK, pullback_series
from trademind_quant.scanner import SKIP_CALENDAR, SKIP_GAPS, SKIP_INVALID, SKIP_NO_DATA, SKIP_STALE, scan
from trademind_quant.strategies import CANDIDATE, TrendPullback

AFTER_CLOSE_FRI = datetime(2026, 11, 27, 11, 0, tzinfo=UTC)  # 16:30 IST Friday


def strategy():
    return TrendPullback(**FAST_PULLBACK)


def test_every_symbol_gets_exactly_one_outcome():
    good = make_bars(pullback_series())
    stale = make_bars(pullback_series(), end=date(2026, 11, 20))
    broken = list(good)
    broken[10] = replace(broken[10], high=broken[10].low - 1)
    gappy = good[:-10] + good[-9:]
    universe = {"GOOD": good, "STALE": stale, "BROKEN": broken, "GAPPY": gappy, "EMPTY": []}

    report = scan(universe, strategy(), AFTER_CLOSE_FRI, CAL)

    by_symbol = {o.symbol: o for o in report.outcomes}
    assert list(by_symbol) == sorted(universe)
    assert by_symbol["GOOD"].result.status == CANDIDATE
    assert by_symbol["STALE"].skip_reason == SKIP_STALE
    assert "sessions behind" in by_symbol["STALE"].detail
    assert by_symbol["BROKEN"].skip_reason == SKIP_INVALID
    assert by_symbol["GAPPY"].skip_reason == SKIP_GAPS
    assert by_symbol["EMPTY"].skip_reason == SKIP_NO_DATA
    assert report.expected_session == date(2026, 11, 27)
    assert [o.symbol for o in report.candidates] == ["GOOD"]
    assert report.counts()["candidate"] == 1
    assert report.strategy["config_hash"] == strategy().config_hash
    assert report.calendar_version.startswith("nse-cm-")


def test_staleness_tolerance_is_configurable():
    one_behind = make_bars(pullback_series(), end=date(2026, 11, 26))
    strict = scan({"X": one_behind}, strategy(), AFTER_CLOSE_FRI, CAL)
    lenient = scan({"X": one_behind}, strategy(), AFTER_CLOSE_FRI, CAL, max_stale_sessions=1)
    assert strict.outcomes[0].skip_reason == SKIP_STALE
    assert lenient.outcomes[0].result is not None


def test_weekend_scan_expects_fridays_session():
    bars = make_bars(pullback_series(), end=date(2026, 11, 27))
    saturday = datetime(2026, 11, 28, 6, 0, tzinfo=UTC)
    report = scan({"X": bars}, strategy(), saturday, CAL)
    assert report.expected_session == date(2026, 11, 27)
    assert report.outcomes[0].result is not None


def test_no_look_ahead_future_bars_change_nothing():
    """A scan as of Friday's close gives identical results whether or not later bars exist."""
    history = make_bars(pullback_series(), end=date(2026, 11, 27))
    extended = make_bars(pullback_series() + [50.0, 40.0, 30.0], end=date(2026, 12, 2))
    assert extended[len(history) - 1].session_date == date(2026, 11, 27)
    assert extended[: len(history)] == history

    a = scan({"X": history}, strategy(), AFTER_CLOSE_FRI, CAL)
    b = scan({"X": extended}, strategy(), AFTER_CLOSE_FRI, CAL)
    assert a.outcomes == b.outcomes


def test_intraday_scan_ignores_todays_unfinished_bar():
    bars = make_bars(pullback_series(), end=date(2026, 11, 27))
    during_session = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)
    report = scan({"X": bars}, strategy(), during_session, CAL)
    assert report.expected_session == date(2026, 11, 26)
    assert report.outcomes[0].last_session == date(2026, 11, 26)


def test_outside_calendar_coverage_is_reported_not_guessed():
    from datetime import time

    from trademind_quant.calendar import NSECalendar

    narrow = NSECalendar({}, {}, frozenset({2026}), "narrow-test", time(9, 15), time(15, 30))
    bars = make_bars(pullback_series(), end=date(2026, 1, 30))  # lookback reaches into 2025
    report = scan({"X": bars}, strategy(), datetime(2026, 1, 30, 11, 0, tzinfo=UTC), narrow)
    assert report.outcomes[0].skip_reason == SKIP_CALENDAR
