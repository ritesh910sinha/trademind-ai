from collections.abc import Callable
from datetime import date

from trademind_quant.bars import Bar
from trademind_quant.calendar import NSECalendar, load_nse_calendar

CAL = load_nse_calendar()


def make_bars(
    closes: list[float],
    end: date = date(2026, 11, 27),
    calendar: NSECalendar = CAL,
    volumes: list[int] | None = None,
    spread: float = 0.01,
    open_fn: Callable[[float, float], float] | None = None,
) -> list[Bar]:
    """Bars on real NSE sessions ending at `end`, one per close, OHLC consistent."""
    sessions = []
    day = end
    from datetime import timedelta

    while len(sessions) < len(closes):
        s = calendar.session(day)
        if s is not None:
            sessions.append(s)
        day -= timedelta(days=1)
    sessions.reverse()

    bars, prev = [], closes[0]
    for i, (s, c) in enumerate(zip(sessions, closes)):
        o = open_fn(prev, c) if open_fn else prev
        h = max(o, c) * (1 + spread)
        l = min(o, c) * (1 - spread)
        v = volumes[i] if volumes else 100_000
        bars.append(Bar(s.session_date, s.open_at, s.close_at, o, h, l, c, v))
        prev = c
    return bars
