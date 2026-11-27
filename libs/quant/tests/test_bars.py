from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from helpers import CAL, make_bars
from trademind_quant.bars import bars_as_of, missing_sessions, validate_bars


def test_valid_series_passes():
    assert validate_bars(make_bars([100 + i for i in range(30)])).ok


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda b: replace(b, high=b.low - 1), "inconsistent OHLC"),
        (lambda b: replace(b, low=-1.0), "positive"),
        (lambda b: replace(b, close=float("nan")), "finite"),
        (lambda b: replace(b, volume=-1), "negative volume"),
        (lambda b: replace(b, start_at=b.start_at.replace(tzinfo=None)), "timezone-aware"),
        (lambda b: replace(b, end_at=b.start_at), "end must be after start"),
        (lambda b: replace(b, session_date=b.session_date + timedelta(days=1)), "session date"),
    ],
)
def test_malformed_bars_are_rejected(mutate, message):
    bars = make_bars([100.0] * 10)
    bars[5] = mutate(bars[5])
    report = validate_bars(bars)
    assert not report.ok
    assert any(message in e for e in report.errors)


def test_duplicate_and_out_of_order_sessions_rejected():
    bars = make_bars([100.0] * 5)
    assert not validate_bars(bars[:3] + [bars[2]]).ok
    assert not validate_bars([bars[1], bars[0]]).ok


def test_bars_as_of_hides_unfinished_and_future_sessions():
    bars = make_bars([100.0] * 5, end=date(2026, 11, 27))
    during_friday = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)
    assert bars_as_of(bars, during_friday)[-1].session_date == date(2026, 11, 26)
    at_close = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)
    assert bars_as_of(bars, at_close)[-1].session_date == date(2026, 11, 27)
    with pytest.raises(ValueError):
        bars_as_of(bars, datetime(2026, 11, 27))


def test_missing_sessions_respects_holidays():
    bars = make_bars([100.0] * 10, end=date(2026, 11, 27))  # spans the 24 Nov holiday
    assert missing_sessions(bars, CAL) == []
    gappy = bars[:3] + bars[4:]
    assert missing_sessions(gappy, CAL) == [bars[3].session_date]
