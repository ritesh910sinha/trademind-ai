"""Bridge between stored candles and the pure-Python quant package."""
from collections.abc import Iterable
from datetime import date, datetime

from trademind_quant.bars import Bar
from trademind_quant.calendar import IST
from trademind_quant.corporate_actions import CorporateAction as QuantAction
from trademind_quant.corporate_actions import adjust_bars

from .models import Candle, CorporateAction, Instrument, MarketDataSource


def candle_to_bar(candle: Candle) -> Bar:
    return Bar(
        session_date=candle.start_at.astimezone(IST).date(),
        start_at=candle.start_at,
        end_at=candle.end_at,
        open=float(candle.open),
        high=float(candle.high),
        low=float(candle.low),
        close=float(candle.close),
        volume=int(candle.volume),
    )


def load_universe(
    source: MarketDataSource,
    instruments: Iterable[Instrument],
    *,
    as_of: datetime,
    lookback: int,
    interval: str = Candle.Interval.DAY,
) -> dict[str, list[Bar]]:
    """The last `lookback` bars per instrument that had closed by `as_of`, oldest first."""
    universe: dict[str, list[Bar]] = {}
    for instrument in instruments:
        recent = (
            Candle.objects.filter(source=source, instrument=instrument, interval=interval, end_at__lte=as_of)
            .order_by("-start_at")[:lookback]
        )
        universe[instrument.symbol] = [candle_to_bar(c) for c in reversed(list(recent))]
    return universe


def historical_universe(start: date, end: date) -> list[Instrument]:
    """Instruments listed at any point in [start, end], so delisted names are not silently dropped."""
    from django.db.models import Q

    return list(
        Instrument.objects.filter(Q(active_from__isnull=True) | Q(active_from__lte=end))
        .filter(Q(active_to__isnull=True) | Q(active_to__gte=start))
        .order_by("symbol")
    )


def load_history(
    source: MarketDataSource, instruments: Iterable[Instrument], *, start: date, end: date,
    interval: str = Candle.Interval.DAY,
) -> dict[str, list[Bar]]:
    """Daily bars from `start` to `end` (IST session dates), split/bonus adjusted."""
    universe: dict[str, list[Bar]] = {}
    for instrument in instruments:
        candles = Candle.objects.filter(
            source=source, instrument=instrument, interval=interval, start_at__date__gte=start, start_at__date__lte=end,
        ).order_by("start_at")
        bars = [candle_to_bar(c) for c in candles]
        actions = [
            QuantAction(a.ex_date, a.kind, a.old_shares, a.new_shares)
            for a in CorporateAction.objects.filter(instrument=instrument, kind__in=["split", "bonus"])
        ]
        universe[instrument.symbol] = adjust_bars(bars, actions) if actions else bars
    return universe
