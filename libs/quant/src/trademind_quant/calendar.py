"""NSE trading calendar: which dates have a session, and when sessions open and close.

Dates outside the verified years raise CalendarCoverageError instead of guessing, because
a wrong calendar silently corrupts staleness checks and backtests.
"""
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import calendar_data

IST = ZoneInfo("Asia/Kolkata")


class CalendarCoverageError(LookupError):
    """The requested date is outside the years this calendar has verified data for."""


@dataclass(frozen=True)
class Session:
    session_date: date
    open_at: datetime  # UTC
    close_at: datetime  # UTC
    kind: str  # "regular" | "special" | "muhurat"
    note: str = ""


def _utc(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=IST).astimezone(UTC)


class NSECalendar:
    def __init__(
        self,
        holidays: dict[date, str],
        special_sessions: dict[date, tuple[str, time, time, str]],
        covered_years: frozenset[int],
        version: str,
        regular_open: time = calendar_data.REGULAR_OPEN,
        regular_close: time = calendar_data.REGULAR_CLOSE,
    ):
        self.holidays = dict(holidays)
        self.special_sessions = dict(special_sessions)
        self.covered_years = frozenset(covered_years)
        self.version = version
        self.regular_open = regular_open
        self.regular_close = regular_close

    def covers(self, day: date) -> bool:
        return day.year in self.covered_years

    def _require(self, day: date) -> None:
        if not self.covers(day):
            years = ", ".join(str(y) for y in sorted(self.covered_years))
            raise CalendarCoverageError(f"NSE calendar has no verified data for {day} (covered: {years}).")

    def session(self, day: date) -> Session | None:
        """The session on an exchange-local date, or None if the market is closed."""
        self._require(day)
        if day in self.special_sessions:
            kind, opens, closes, note = self.special_sessions[day]
            return Session(day, _utc(day, opens), _utc(day, closes), kind, note)
        if day.weekday() >= 5 or day in self.holidays:
            return None
        return Session(day, _utc(day, self.regular_open), _utc(day, self.regular_close), "regular")

    def is_trading_day(self, day: date) -> bool:
        return self.session(day) is not None

    def sessions(self, start: date, end: date) -> list[Session]:
        if end < start:
            return []
        found = []
        day = start
        while day <= end:
            session = self.session(day)
            if session is not None:
                found.append(session)
            day += timedelta(days=1)
        return found

    def previous_session(self, day: date) -> Session:
        """The last session strictly before an exchange-local date."""
        probe = day - timedelta(days=1)
        for _ in range(31):
            session = self.session(probe)
            if session is not None:
                return session
            probe -= timedelta(days=1)
        raise CalendarCoverageError(f"No session found in the 31 days before {day}.")

    def latest_closed_session(self, as_of: datetime) -> Session:
        """The most recent session whose close is at or before `as_of` (timezone-aware)."""
        if as_of.tzinfo is None:
            raise ValueError("as_of must be timezone-aware.")
        local_day = as_of.astimezone(IST).date()
        today = self.session(local_day)
        if today is not None and today.close_at <= as_of:
            return today
        return self.previous_session(local_day)


def load_nse_calendar() -> NSECalendar:
    return NSECalendar(
        holidays=calendar_data.HOLIDAYS,
        special_sessions=calendar_data.SPECIAL_SESSIONS,
        covered_years=calendar_data.COVERED_YEARS,
        version=calendar_data.VERSION,
    )
