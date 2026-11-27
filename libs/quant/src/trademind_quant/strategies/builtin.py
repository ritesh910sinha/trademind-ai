"""Built-in swing strategies. Rules are deliberately simple and fully explainable; whether
they have any edge is an empirical question for Stage 5 backtests, not an assumption."""
from collections.abc import Sequence
from decimal import Decimal

from .. import indicators as ind
from ..bars import Bar
from .base import Condition, Levels, Strategy, round_to_tick


def _levels(close: float, atr_value: float, stop_mult: float, rr: float, tick: Decimal) -> Levels | None:
    entry = round_to_tick(close, tick, up=False)
    stop = round_to_tick(close - stop_mult * atr_value, tick, up=False)
    if stop <= 0 or stop >= entry:
        return None
    target = round_to_tick(float(entry) + rr * float(entry - stop), tick, up=True)
    return Levels(entry, stop, target)


class TrendPullback(Strategy):
    """Buy a pullback inside an established uptrend.

    Uptrend: close > SMA(fast) > SMA(slow). Pullback: RSI in [rsi_low, rsi_high] and close
    within `max_distance_atr` ATRs of EMA(pullback_ema). Trigger: close above the prior close.
    """

    name = "trend_pullback"
    version = "1"
    defaults = {
        "sma_fast": 50, "sma_slow": 200, "pullback_ema": 20, "rsi_period": 14,
        "rsi_low": 40.0, "rsi_high": 55.0, "atr_period": 14, "max_distance_atr": 1.0,
        "stop_atr": 2.0, "reward_risk": 2.0,
    }

    def required_bars(self) -> int:
        p = self.params
        return max(p["sma_slow"], p["pullback_ema"], p["rsi_period"] + 1, p["atr_period"]) + 1

    def _evaluate(self, bars: Sequence[Bar], tick: Decimal):
        p = self.params
        c = [b.close for b in bars]
        h = [b.high for b in bars]
        l = [b.low for b in bars]
        close, prev_close = c[-1], c[-2]
        fast, slow = ind.sma(c, p["sma_fast"])[-1], ind.sma(c, p["sma_slow"])[-1]
        pull = ind.ema(c, p["pullback_ema"])[-1]
        r = ind.rsi(c, p["rsi_period"])[-1]
        a = ind.atr(h, l, c, p["atr_period"])[-1]
        distance = abs(close - pull) / a if a else None

        values = {"close": close, "sma_fast": fast, "sma_slow": slow, "ema_pullback": pull, "rsi": r, "atr": a,
                  "distance_atr": distance}
        conditions = [
            Condition("close_above_sma_fast", close > fast, close, f"> SMA{p['sma_fast']} ({fast:.2f})"),
            Condition("sma_fast_above_sma_slow", fast > slow, fast, f"> SMA{p['sma_slow']} ({slow:.2f})"),
            Condition("rsi_in_pullback_zone", p["rsi_low"] <= r <= p["rsi_high"], r, f"{p['rsi_low']}–{p['rsi_high']}"),
            Condition("near_pullback_ema", distance is not None and distance <= p["max_distance_atr"], distance,
                      f"<= {p['max_distance_atr']} ATR from EMA{p['pullback_ema']}"),
            Condition("close_above_prior_close", close > prev_close, close, f"> {prev_close:.2f}"),
        ]
        return conditions, values, _levels(close, a, p["stop_atr"], p["reward_risk"], tick)


class Breakout(Strategy):
    """Buy a close above the prior N-session high on expanded volume with a trending ADX."""

    name = "breakout"
    version = "1"
    defaults = {
        "lookback": 20, "volume_period": 20, "volume_mult": 1.5, "adx_period": 14, "adx_min": 20.0,
        "atr_period": 14, "stop_atr": 1.5, "reward_risk": 2.0,
    }

    def required_bars(self) -> int:
        p = self.params
        return max(p["lookback"] + 1, p["volume_period"] + 1, 2 * p["adx_period"], p["atr_period"]) + 1

    def _evaluate(self, bars: Sequence[Bar], tick: Decimal):
        p = self.params
        c = [b.close for b in bars]
        h = [b.high for b in bars]
        l = [b.low for b in bars]
        v = [float(b.volume) for b in bars]
        close = c[-1]
        prior_high = max(h[-p["lookback"] - 1 : -1])  # excludes today
        avg_volume = sum(v[-p["volume_period"] - 1 : -1]) / p["volume_period"]  # excludes today
        a = ind.atr(h, l, c, p["atr_period"])[-1]
        adx_value = ind.adx(h, l, c, p["adx_period"])[0][-1]
        volume_ratio = v[-1] / avg_volume if avg_volume else None

        values = {"close": close, "prior_high": prior_high, "volume_ratio": volume_ratio, "adx": adx_value, "atr": a}
        conditions = [
            Condition("close_above_prior_high", close > prior_high, close, f"> {p['lookback']}-session high ({prior_high:.2f})"),
            Condition("volume_expansion", volume_ratio is not None and volume_ratio >= p["volume_mult"], volume_ratio,
                      f">= {p['volume_mult']}x {p['volume_period']}-session average"),
            Condition("adx_trending", adx_value is not None and adx_value >= p["adx_min"], adx_value, f">= {p['adx_min']}"),
        ]
        return conditions, values, _levels(close, a, p["stop_atr"], p["reward_risk"], tick)


REGISTRY: dict[str, type[Strategy]] = {cls.name: cls for cls in (TrendPullback, Breakout)}


def get_strategy(name: str, **params) -> Strategy:
    try:
        return REGISTRY[name](**params)
    except KeyError:
        raise KeyError(f"Unknown strategy '{name}'. Available: {sorted(REGISTRY)}") from None
