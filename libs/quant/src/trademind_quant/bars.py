"""Daily bar model, validation and point-in-time (as-of) selection."""
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from math import isfinite

from .calendar import IST, CalendarCoverageError, NSECalendar


@dataclass(frozen=True)
class Bar:
    session_date: date  # exchange-local (IST) trading date
    start_at: datetime  # UTC, timezone-aware
    end_at: datetime  # UTC, timezone-aware
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass
class DataQualityReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_bars(bars: Sequence[Bar]) -> DataQualityReport:
    """Structural checks that make a series unusable if they fail."""
    report = DataQualityReport()
    previous: Bar | None = None
    for i, bar in enumerate(bars):
        where = f"bar {i} ({bar.session_date})"
        if bar.start_at.tzinfo is None or bar.end_at.tzinfo is None:
            report.errors.append(f"{where}: timestamps must be timezone-aware")
            continue
        if bar.end_at <= bar.start_at:
            report.errors.append(f"{where}: end must be after start")
        if bar.start_at.astimezone(IST).date() != bar.session_date:
            report.errors.append(f"{where}: session date does not match start time in IST")
        prices = (bar.open, bar.high, bar.low, bar.close)
        if not all(isinstance(p, (int, float)) and isfinite(p) for p in prices):
            report.errors.append(f"{where}: prices must be finite numbers")
            continue
        if min(prices) <= 0:
            report.errors.append(f"{where}: prices must be positive")
        if bar.high < max(bar.open, bar.close, bar.low) or bar.low > min(bar.open, bar.close):
            report.errors.append(f"{where}: inconsistent OHLC")
        if bar.volume < 0:
            report.errors.append(f"{where}: negative volume")
        if previous is not None and bar.session_date <= previous.session_date:
            report.errors.append(f"{where}: duplicate or out-of-order session")
        previous = bar
    return report


def bars_as_of(bars: Sequence[Bar], as_of: datetime) -> list[Bar]:
    """Bars whose session had closed by `as_of`. Anything later is invisible."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware.")
    return [b for b in bars if b.end_at <= as_of]


def missing_sessions(bars: Sequence[Bar], calendar: NSECalendar) -> list[date]:
    """Exchange sessions between the first and last bar that have no bar.

    Raises CalendarCoverageError if the span leaves the calendar's verified years.
    """
    if len(bars) < 2:
        return []
    have = {b.session_date for b in bars}
    expected = calendar.sessions(bars[0].session_date, bars[-1].session_date)
    return [s.session_date for s in expected if s.session_date not in have]


__all__ = [
    "Bar",
    "CalendarCoverageError",
    "DataQualityReport",
    "bars_as_of",
    "missing_sessions",
    "validate_bars",
]
