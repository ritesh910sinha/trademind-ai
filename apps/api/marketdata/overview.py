"""Market snapshot for the trade desk: one row of quote and technical stats per instrument.

Only closed bars are used (end_at <= as_of), so nothing here can leak a session that has not
finished. Money is returned as strings with two decimals; ratios as plain numbers.
"""
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Q
from trademind_quant import indicators as ind

from .models import Candle, Instrument, MarketDataSource
from .providers.fixture import IST

LOOKBACK = 260  # about one year of sessions, for 52-week high/low and the 200-day average
SPARK = 30
PAISE = Decimal("0.01")


def _money(v) -> str | None:
    return None if v is None else str(Decimal(str(v)).quantize(PAISE, rounding=ROUND_HALF_UP))


def _num(v, places: int = 2) -> float | None:
    return None if v is None else round(float(v), places)


def _trend(close: float, sma50: float | None, sma200: float | None) -> str:
    if sma50 is None:
        return "unknown"
    if sma200 is not None:
        if close > sma50 > sma200:
            return "uptrend"
        if close < sma50 < sma200:
            return "downtrend"
        return "sideways"
    return "uptrend" if close > sma50 else "downtrend"


def instrument_stats(instrument: Instrument, candles: list[Candle]) -> dict | None:
    """Stats for one instrument from its closed daily candles, oldest first."""
    if not candles:
        return None
    closes = [float(c.close) for c in candles]
    highs = [float(c.high) for c in candles]
    lows = [float(c.low) for c in candles]
    vols = [int(c.volume) for c in candles]
    last, prev = candles[-1], (candles[-2] if len(candles) > 1 else None)
    change = (last.close - prev.close) if prev else None
    change_pct = float(change / prev.close * 100) if prev and prev.close else None

    def latest(series):
        return series[-1] if series else None

    sma20 = latest(ind.sma(closes, 20))
    sma50 = latest(ind.sma(closes, 50))
    sma200 = latest(ind.sma(closes, 200))
    rsi14 = latest(ind.rsi(closes, 14)) if len(closes) > 14 else None
    atr14 = latest(ind.atr(highs, lows, closes, 14)) if len(closes) > 14 else None
    window = candles[-20:]
    avg_vol20 = sum(int(c.volume) for c in window) / len(window)
    year = candles[-252:]

    return {
        "id": str(instrument.id),
        "symbol": instrument.symbol,
        "name": instrument.name,
        "session_date": last.start_at.astimezone(IST).date().isoformat(),
        "last": _money(last.close),
        "prev_close": _money(prev.close) if prev else None,
        "change": _money(change) if change is not None else None,
        "change_pct": _num(change_pct),
        "open": _money(last.open),
        "high": _money(last.high),
        "low": _money(last.low),
        "volume": vols[-1],
        "avg_volume_20": int(avg_vol20),
        "volume_ratio": _num(vols[-1] / avg_vol20) if avg_vol20 else None,
        "turnover": _money(last.close * last.volume),
        "high_52w": _money(max(float(c.high) for c in year)),
        "low_52w": _money(min(float(c.low) for c in year)),
        "sma20": _money(sma20) if sma20 is not None else None,
        "sma50": _money(sma50) if sma50 is not None else None,
        "sma200": _money(sma200) if sma200 is not None else None,
        "rsi14": _num(rsi14, 1),
        "atr14": _money(atr14) if atr14 is not None else None,
        "atr_pct": _num(atr14 / closes[-1] * 100) if atr14 else None,
        "trend": _trend(closes[-1], sma50, sma200),
        "spark": [_num(c) for c in closes[-SPARK:]],
    }


def display_source(code: str | None = None) -> MarketDataSource | None:
    sources = MarketDataSource.objects.filter(state=MarketDataSource.State.ACTIVE, display_allowed=True)
    if code:
        sources = sources.filter(code=code)
    return sources.order_by("is_synthetic", "code").first()


def market_overview(source: MarketDataSource, as_of: datetime) -> dict:
    today = as_of.date()
    instruments = (
        Instrument.objects.filter(Q(active_from__isnull=True) | Q(active_from__lte=today))
        .filter(Q(active_to__isnull=True) | Q(active_to__gte=today))
        .order_by("symbol")
    )
    rows = []
    for instrument in instruments:
        recent = list(
            Candle.objects.filter(source=source, instrument=instrument, interval=Candle.Interval.DAY, end_at__lte=as_of)
            .order_by("-start_at")[:LOOKBACK]
        )
        stats = instrument_stats(instrument, list(reversed(recent)))
        if stats:
            rows.append(stats)

    sessions = sorted({r["session_date"] for r in rows})
    latest = sessions[-1] if sessions else None
    current = [r for r in rows if r["session_date"] == latest and r["change_pct"] is not None]
    breadth = {
        "advancers": sum(1 for r in current if r["change_pct"] > 0),
        "decliners": sum(1 for r in current if r["change_pct"] < 0),
        "unchanged": sum(1 for r in current if r["change_pct"] == 0),
        "avg_change_pct": _num(sum(r["change_pct"] for r in current) / len(current)) if current else None,
        "above_sma50": sum(1 for r in rows if r["sma50"] and Decimal(r["last"]) > Decimal(r["sma50"])),
    }
    return {
        "as_of": as_of.isoformat(),
        "session_date": latest,
        "source": {"code": source.code, "provider": source.provider, "is_live": source.is_live, "is_synthetic": source.is_synthetic},
        "breadth": breadth,
        "instruments": rows,
    }
