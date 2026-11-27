"""Deterministic synthetic daily bars for development and tests.

These prices are generated, not market data. Symbols are clearly fictional (DEMO*) so the
output cannot be mistaken for a real NSE listing. The same symbol and date always give the
same bar, whatever date range is requested.

Sessions follow the NSE calendar (holidays, Budget-day and Muhurat sessions) for the years it
covers. Beyond that, weekdays are used and every bar is flagged `calendar_unverified`. Sessions
that have not closed yet are never generated.
"""
import hashlib
import random
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from trademind_quant.calendar import IST, load_nse_calendar

from .base import ProviderBar, ProviderBatch

SOURCE_CODE = "fixture"
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
EPOCH = date(2024, 1, 1)
TICK = Decimal("0.05")
CALENDAR = load_nse_calendar()

# symbol -> (name, starting price)
DEMO_INSTRUMENTS: dict[str, tuple[str, Decimal]] = {
    "DEMOALPHA": ("Demo Alpha Industries (synthetic)", Decimal("250")),
    "DEMOBETA": ("Demo Beta Finance (synthetic)", Decimal("1200")),
    "DEMOGAMMA": ("Demo Gamma Pharma (synthetic)", Decimal("85")),
}


def _to_tick(value: float) -> Decimal:
    ticks = (Decimal(str(value)) / TICK).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return max(ticks, Decimal("1")) * TICK


def _seed(symbol: str) -> int:
    return int.from_bytes(hashlib.sha256(symbol.encode()).digest()[:8], "big")


def session_bounds(day: date) -> tuple[datetime, datetime]:
    """Regular session open/close for an exchange-local date, as UTC instants."""
    start = datetime.combine(day, SESSION_OPEN, tzinfo=IST).astimezone(UTC)
    end = datetime.combine(day, SESSION_CLOSE, tzinfo=IST).astimezone(UTC)
    return start, end


def _session(day: date) -> tuple[datetime, datetime, tuple[str, ...]] | None:
    if CALENDAR.covers(day):
        s = CALENDAR.session(day)
        if s is None:
            return None
        flags = ("synthetic",) if s.kind == "regular" else ("synthetic", f"{s.kind}_session")
        return s.open_at, s.close_at, flags
    if day.weekday() >= 5:
        return None
    start, end = session_bounds(day)
    return start, end, ("synthetic", "calendar_unverified")


class FixtureProvider:
    source_code = SOURCE_CODE

    def fetch_daily(self, symbol: str, start: date, end: date, *, now: datetime | None = None) -> ProviderBatch:
        if symbol not in DEMO_INSTRUMENTS:
            raise KeyError(f"Unknown fixture symbol '{symbol}'.")
        if start < EPOCH or end < start:
            raise ValueError(f"Fixture data covers {EPOCH} onwards and needs start <= end.")
        now = now or timezone.now()

        rng = random.Random(_seed(symbol))
        price = float(DEMO_INSTRUMENTS[symbol][1])
        bars: list[ProviderBar] = []
        day = EPOCH
        while day <= end:
            session = _session(day)
            if session is not None:
                # Draw every value every session so a bar never depends on the requested range.
                drift, gap, wick_up, wick_down, vol = (rng.gauss(0.0004, 0.018), rng.gauss(0, 0.006),
                                                       rng.random(), rng.random(), rng.random())
                open_ = price * (1 + gap)
                close = max(open_ * (1 + drift), float(TICK))
                high = max(open_, close) * (1 + 0.01 * wick_up)
                low = min(open_, close) * (1 - 0.01 * wick_down)
                price = close
                s, e, flags = session
                if day >= start and e <= now:
                    o, h, l, c = _to_tick(open_), _to_tick(high), _to_tick(low), _to_tick(close)
                    h = max(h, o, c)
                    l = min(l, o, c)
                    bars.append(ProviderBar(s, e, o, h, l, c, int(100_000 + vol * 900_000), flags))
            day += timedelta(days=1)

        return ProviderBatch(SOURCE_CODE, symbol, "1d", now, tuple(bars))
