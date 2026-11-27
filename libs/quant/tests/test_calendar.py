from datetime import UTC, date, datetime, time

import pytest

from trademind_quant import calendar_data
from trademind_quant.calendar import CalendarCoverageError, NSECalendar, load_nse_calendar

cal = load_nse_calendar()


def test_regular_weekday_session_times_in_utc():
    s = cal.session(date(2026, 11, 27))  # Friday
    assert s.kind == "regular"
    assert s.open_at == datetime(2026, 11, 27, 3, 45, tzinfo=UTC)
    assert s.close_at == datetime(2026, 11, 27, 10, 0, tzinfo=UTC)


def test_weekends_and_holidays_are_closed():
    assert cal.session(date(2026, 11, 28)) is None  # Saturday
    assert cal.session(date(2026, 11, 24)) is None  # Guru Nanak Jayanti
    assert cal.session(date(2026, 1, 15)) is None  # added by later circular


def test_special_sessions_override_weekends_and_holidays():
    budget = cal.session(date(2026, 2, 1))  # Sunday budget session
    assert budget.kind == "special"
    muhurat = cal.session(date(2025, 10, 21))  # listed holiday with Muhurat session
    assert muhurat.kind == "muhurat"
    assert muhurat.open_at == datetime(2025, 10, 21, 8, 15, tzinfo=UTC)  # 13:45 IST


def test_holiday_counts_match_circulars():
    weekday_holidays = {y: 0 for y in (2025, 2026)}
    for d in calendar_data.HOLIDAYS:
        if d.year in weekday_holidays:
            assert d.weekday() < 5, f"{d} is a weekend; list weekday closures only"
            weekday_holidays[d.year] += 1
    assert weekday_holidays[2025] == 14  # NSE/CMTR/65587
    assert weekday_holidays[2026] == 16  # 15 in NSE/CMTR/71775 + 15 Jan (NSE/CMTR/72260)


def test_trading_day_count_2025():
    # 261 weekdays - 14 holidays + Saturday budget session + Muhurat session on a listed holiday
    sessions = cal.sessions(date(2025, 1, 1), date(2025, 12, 31))
    assert len(sessions) == 261 - 14 + 1 + 1


def test_latest_closed_session():
    # Friday during market hours -> Thursday's session
    assert cal.latest_closed_session(datetime(2026, 11, 27, 6, 0, tzinfo=UTC)).session_date == date(2026, 11, 26)
    # Friday exactly at close -> Friday
    assert cal.latest_closed_session(datetime(2026, 11, 27, 10, 0, tzinfo=UTC)).session_date == date(2026, 11, 27)
    # Monday morning after a weekend -> Friday
    assert cal.latest_closed_session(datetime(2026, 11, 30, 2, 0, tzinfo=UTC)).session_date == date(2026, 11, 27)
    # Wednesday after the 24 Nov holiday -> Monday 23 Nov
    assert cal.latest_closed_session(datetime(2026, 11, 25, 3, 0, tzinfo=UTC)).session_date == date(2026, 11, 23)


def test_latest_closed_session_requires_aware_datetime():
    with pytest.raises(ValueError):
        cal.latest_closed_session(datetime(2026, 11, 27, 12, 0))


def test_uncovered_years_raise_instead_of_guessing():
    with pytest.raises(CalendarCoverageError):
        cal.session(date(2027, 1, 4))
    with pytest.raises(CalendarCoverageError):
        cal.latest_closed_session(datetime(2027, 1, 5, 12, 0, tzinfo=UTC))


def test_custom_calendar_for_tests():
    custom = NSECalendar({}, {}, frozenset({2030}), "test", time(9, 0), time(15, 0))
    s = custom.session(date(2030, 1, 1))
    assert s.open_at == datetime(2030, 1, 1, 3, 30, tzinfo=UTC)
