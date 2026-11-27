from decimal import Decimal

import pytest

from helpers import make_bars
from trademind_quant.strategies import (
    CANDIDATE, INSUFFICIENT_DATA, NO_SIGNAL, REGISTRY, Breakout, TrendPullback, get_strategy,
)
from trademind_quant.strategies.base import round_to_tick

# Small periods keep the synthetic series short and the expected values easy to reason about.
FAST_PULLBACK = dict(sma_fast=10, sma_slow=30, pullback_ema=5, rsi_low=35.0, rsi_high=65.0)


def pullback_series():
    """Choppy uptrend (+2% / -1% alternating), a two-day dip, then a bounce."""
    closes, price = [], 100.0
    for i in range(60):
        price *= 1.02 if i % 2 == 0 else 0.99
        closes.append(price)
    top = closes[-1]
    return closes + [top * 0.99, top * 0.98, top * 0.995]


def test_trend_pullback_candidate_with_levels():
    result = TrendPullback(**FAST_PULLBACK).evaluate(make_bars(pullback_series()))
    failed = [c.name for c in result.conditions if not c.passed]
    assert result.status == CANDIDATE, failed
    lv = result.levels
    assert lv.stop < lv.entry_reference < lv.target
    assert lv.reward_to_risk >= Decimal("1.99")
    for price in (lv.entry_reference, lv.stop, lv.target):
        assert price % Decimal("0.05") == 0
    assert result.side == "long"


def test_trend_pullback_rejects_downtrend_and_explains_why():
    falling = [100 * 0.99**i for i in range(64)]
    result = TrendPullback(**FAST_PULLBACK).evaluate(make_bars(falling))
    assert result.status == NO_SIGNAL
    assert result.levels is None
    failed = {c.name for c in result.conditions if not c.passed}
    assert {"close_above_sma_fast", "sma_fast_above_sma_slow"} <= failed


def test_breakout_candidate():
    base = [100 + (i % 5) * 0.5 + i * 0.2 for i in range(60)]  # rising, choppy
    closes = base + [base[-1] * 1.04]  # breakout close
    volumes = [100_000] * 60 + [250_000]
    result = Breakout(adx_min=15.0).evaluate(make_bars(closes, volumes=volumes))
    failed = [(c.name, c.value) for c in result.conditions if not c.passed]
    assert result.status == CANDIDATE, failed


def test_breakout_needs_volume():
    base = [100 + (i % 5) * 0.5 + i * 0.2 for i in range(60)]
    result = Breakout(adx_min=15.0).evaluate(make_bars(base + [base[-1] * 1.04]))  # flat volume
    assert result.status == NO_SIGNAL
    assert not next(c for c in result.conditions if c.name == "volume_expansion").passed


def test_insufficient_data():
    result = TrendPullback().evaluate(make_bars([100.0] * 50))  # default needs 201 bars
    assert result.status == INSUFFICIENT_DATA
    assert TrendPullback().required_bars() == 201


def test_results_are_deterministic_and_serialisable():
    bars = make_bars(pullback_series())
    a = TrendPullback(**FAST_PULLBACK).evaluate(bars)
    b = TrendPullback(**FAST_PULLBACK).evaluate(bars)
    assert a == b
    d = a.to_dict()
    assert d["levels"]["stop"] == str(a.levels.stop)
    assert d["session_date"] == bars[-1].session_date.isoformat()


def test_config_hash_tracks_parameters():
    assert TrendPullback().config_hash == TrendPullback().config_hash
    assert TrendPullback().config_hash != TrendPullback(rsi_low=30.0).config_hash
    with pytest.raises(ValueError):
        TrendPullback(not_a_param=1)


def test_registry():
    assert set(REGISTRY) == {"trend_pullback", "breakout"}
    assert get_strategy("breakout", lookback=55).params["lookback"] == 55
    with pytest.raises(KeyError):
        get_strategy("martingale")


def test_round_to_tick():
    assert round_to_tick(101.23, Decimal("0.05"), up=False) == Decimal("101.20")
    assert round_to_tick(101.23, Decimal("0.05"), up=True) == Decimal("101.25")
    assert round_to_tick(101.25, Decimal("0.05"), up=True) == Decimal("101.25")
    assert str(round_to_tick(150.0, Decimal("0.05"), up=True)) == "150.00"
