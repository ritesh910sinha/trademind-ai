"""Deterministic synthetic daily bars for development and tests.

These prices are generated, not market data. Symbols are clearly fictional (DEMO*) so the
output cannot be mistaken for a real NSE listing. The same symbol and date always give the
same bar, whatever date range is requested.

Weekends are skipped; exchange holidays are not (the NSE calendar arrives in Stage 3).
"""
import hashlib
import random
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone

from .base import ProviderBar, ProviderBatch

SOURCE_CODE = "fixture"
IST = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
EPOCH = date(2024, 1, 1)
TICK = Decimal("0.05")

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
    """Session open/close for an exchange-local date, as UTC instants."""
    start = datetime.combine(day, SESSION_OPEN, tzinfo=IST).astimezone(UTC)
    end = datetime.combine(day, SESSION_CLOSE, tzinfo=IST).astimezone(UTC)
    return start, end


class FixtureProvider:
    source_code = SOURCE_CODE

    def fetch_daily(self, symbol: str, start: date, end: date) -> ProviderBatch:
        if symbol not in DEMO_INSTRUMENTS:
            raise KeyError(f"Unknown fixture symbol '{symbol}'.")
        if start < EPOCH or end < start:
            raise ValueError(f"Fixture data covers {EPOCH} onwards and needs start <= end.")

        rng = random.Random(_seed(symbol))
        price = float(DEMO_INSTRUMENTS[symbol][1])
        bars: list[ProviderBar] = []
        day = EPOCH
        while day <= end:
            if day.weekday() < 5:
                # Draw every value every trading day so a bar never depends on the requested range.
                drift, gap, wick_up, wick_down, vol = (rng.gauss(0.0004, 0.018), rng.gauss(0, 0.006),
                                                       rng.random(), rng.random(), rng.random())
                open_ = price * (1 + gap)
                close = max(open_ * (1 + drift), float(TICK))
                high = max(open_, close) * (1 + 0.01 * wick_up)
                low = min(open_, close) * (1 - 0.01 * wick_down)
                price = close
                if day >= start:
                    o, h, l, c = _to_tick(open_), _to_tick(high), _to_tick(low), _to_tick(close)
                    h = max(h, o, c)
                    l = min(l, o, c)
                    s, e = session_bounds(day)
                    bars.append(ProviderBar(s, e, o, h, l, c, int(100_000 + vol * 900_000), ("synthetic",)))
            day += timedelta(days=1)

        return ProviderBatch(SOURCE_CODE, symbol, "1d", timezone.now(), tuple(bars))
