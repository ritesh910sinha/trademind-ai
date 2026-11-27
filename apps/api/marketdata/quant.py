"""Bridge between stored candles and the pure-Python quant package."""
from collections.abc import Iterable
from datetime import datetime

from trademind_quant.bars import Bar
from trademind_quant.calendar import IST

from .models import Candle, Instrument, MarketDataSource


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
