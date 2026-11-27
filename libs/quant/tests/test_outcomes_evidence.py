from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from helpers import make_bars
from trademind_quant.evidence import ACTIVE, INCUBATING, UNDER_REVIEW, summarize, wilson_interval
from trademind_quant.outcomes import EXPIRED, PENDING, STOP, TARGET, evaluate_outcome
from trademind_quant.strategies.base import Levels

LEVELS = Levels(D("100"), D("95"), D("110"))  # risk 5, target +2R
LATE = datetime(2027, 6, 1, tzinfo=UTC)


def series(path, end=date(2026, 11, 27)):
    """First bar is the signal session (close 100); following bars from `path` of (o,h,l,c)."""
    bars = make_bars([100.0] * (len(path) + 1), end=end)
    out = [bars[0]]
    for bar, (o, h, l, c) in zip(bars[1:], path):
        out.append(replace(bar, open=o, high=h, low=l, close=c))
    return out


def outcome(path, **kw):
    bars = series(path)
    return evaluate_outcome(LEVELS, bars[0].session_date, bars, kw.pop("as_of", LATE), **kw), bars


def test_target_hit():
    o, bars = outcome([(100, 104, 99, 103), (103, 111, 102, 109)])
    assert o.status == TARGET and o.exit_price == D("110") and o.realized_r == D("2")
    assert o.exit_session == bars[2].session_date and o.sessions_observed == 2


def test_stop_hit():
    o, _ = outcome([(100, 101, 94, 96)])
    assert o.status == STOP and o.exit_price == D("95") and o.realized_r == D("-1")


def test_same_bar_touching_both_assumes_stop_first():
    o, _ = outcome([(100, 112, 94, 105)])
    assert o.status == STOP and o.realized_r == D("-1")


def test_gaps_exit_at_open():
    down, _ = outcome([(90, 92, 88, 91)])
    assert down.status == STOP and down.exit_price == D("90") and down.realized_r == D("-2")
    up, _ = outcome([(115, 118, 114, 117)])
    assert up.status == TARGET and up.exit_price == D("115") and up.realized_r == D("3")


def test_expiry_and_excursions():
    o, _ = outcome([(100, 104, 98, 102)] * 3, horizon_sessions=3)
    assert o.status == EXPIRED and o.realized_r == D("0.4")
    assert o.mfe_r == D("0.8") and o.mae_r == D("0.4")


def test_pending_until_horizon_complete():
    o, _ = outcome([(100, 104, 98, 102)] * 2, horizon_sessions=5)
    assert o.status == PENDING and not o.is_final and o.sessions_observed == 2


def test_no_look_ahead_uses_only_closed_sessions():
    path = [(100, 104, 98, 102), (102, 112, 101, 111)]  # target on the 2nd session
    bars = series(path)
    before_second_close = bars[2].start_at  # second session not closed yet
    early = evaluate_outcome(LEVELS, bars[0].session_date, bars, before_second_close)
    assert early.status == PENDING and early.sessions_observed == 1
    late = evaluate_outcome(LEVELS, bars[0].session_date, bars, LATE)
    assert late.status == TARGET


def test_signal_session_itself_is_ignored():
    bars = series([(100, 101, 99, 100)])
    bars[0] = replace(bars[0], low=50.0, high=150.0)  # wild signal-day range must not count
    o = evaluate_outcome(LEVELS, bars[0].session_date, bars, LATE, horizon_sessions=1)
    assert o.status == EXPIRED


def test_invalid_inputs():
    with pytest.raises(ValueError):
        evaluate_outcome(Levels(D("100"), D("100"), D("110")), date(2026, 1, 1), [], LATE)
    with pytest.raises(ValueError):
        evaluate_outcome(LEVELS, date(2026, 1, 1), [], LATE, horizon_sessions=0)


# ---- evidence ----


def test_evidence_empty_and_incubating():
    assert summarize([]).status == INCUBATING
    s = summarize([D("2"), D("-1"), D("-1")])
    assert s.n == 3 and s.wins == 1 and s.losses == 2
    assert s.avg_r == D("0") and s.profit_factor == D("1")
    assert s.max_drawdown_r == D("2")
    assert s.status == INCUBATING


def test_evidence_status_rules():
    good = summarize([D("2"), D("-1")] * 20, min_sample=30)
    assert good.status == ACTIVE and good.avg_r == D("0.5") and good.hit_rate == D("0.5")
    bad = summarize([D("1"), D("-1"), D("-1")] * 12, min_sample=30)
    assert bad.status == UNDER_REVIEW and bad.avg_r < 0


def test_wilson_interval():
    low, high = wilson_interval(50, 100)
    assert 0.40 < low < 0.41 and 0.59 < high < 0.60
    assert wilson_interval(0, 0) == (0.0, 1.0)
