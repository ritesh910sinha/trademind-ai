"""NSE Capital Market (equity) segment calendar data, transcribed from NSE circulars.

Only years listed in COVERED_YEARS are trusted. NSE adds ad-hoc holidays during the year
(for example election days), so this file must be updated when NSE issues a circular.
Times are exchange-local (Asia/Kolkata) normal-market open/close.
"""
from datetime import date, time

REGULAR_OPEN = time(9, 15)
REGULAR_CLOSE = time(15, 30)

# date -> description. Weekday closures only; weekends are closed unless listed in SPECIAL_SESSIONS.
HOLIDAYS: dict[date, str] = {
    # 2024 — annual list plus later circulars (22 Jan special holiday, 20 May and 20 Nov elections)
    date(2024, 1, 22): "Special holiday (Maharashtra public holiday)",
    date(2024, 1, 26): "Republic Day",
    date(2024, 3, 8): "Mahashivratri",
    date(2024, 3, 25): "Holi",
    date(2024, 3, 29): "Good Friday",
    date(2024, 4, 11): "Id-Ul-Fitr (Ramzan Id)",
    date(2024, 4, 17): "Shri Ram Navami",
    date(2024, 5, 1): "Maharashtra Day",
    date(2024, 5, 20): "General Parliamentary Elections (Mumbai)",
    date(2024, 6, 17): "Bakri Id",
    date(2024, 7, 17): "Muharram",
    date(2024, 8, 15): "Independence Day / Parsi New Year",
    date(2024, 10, 2): "Mahatma Gandhi Jayanti",
    date(2024, 11, 1): "Diwali Laxmi Pujan (Muhurat session held)",
    date(2024, 11, 15): "Gurunanak Jayanti",
    date(2024, 11, 20): "Maharashtra Assembly Elections",
    date(2024, 12, 25): "Christmas",
    # 2025 — NSE/CMTR/65587 (13 Dec 2024)
    date(2025, 2, 26): "Mahashivratri",
    date(2025, 3, 14): "Holi",
    date(2025, 3, 31): "Id-Ul-Fitr (Ramadan Eid)",
    date(2025, 4, 10): "Shri Mahavir Jayanti",
    date(2025, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2025, 4, 18): "Good Friday",
    date(2025, 5, 1): "Maharashtra Day",
    date(2025, 8, 15): "Independence Day",
    date(2025, 8, 27): "Ganesh Chaturthi",
    date(2025, 10, 2): "Mahatma Gandhi Jayanti / Dussehra",
    date(2025, 10, 21): "Diwali Laxmi Pujan (Muhurat session held)",
    date(2025, 10, 22): "Diwali-Balipratipada",
    date(2025, 11, 5): "Prakash Gurpurb Sri Guru Nanak Dev",
    date(2025, 12, 25): "Christmas",
    # 2026 — NSE/CMTR/71775 (12 Dec 2025) plus NSE/CMTR/72260 (15 Jan election holiday)
    date(2026, 1, 15): "Municipal Corporation Elections (Maharashtra)",
    date(2026, 1, 26): "Republic Day",
    date(2026, 3, 3): "Holi",
    date(2026, 3, 26): "Shri Ram Navami",
    date(2026, 3, 31): "Shri Mahavir Jayanti",
    date(2026, 4, 3): "Good Friday",
    date(2026, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2026, 5, 1): "Maharashtra Day",
    date(2026, 5, 28): "Bakri Id",
    date(2026, 6, 26): "Muharram",
    date(2026, 9, 14): "Ganesh Chaturthi",
    date(2026, 10, 2): "Mahatma Gandhi Jayanti",
    date(2026, 10, 20): "Dussehra",
    date(2026, 11, 10): "Diwali-Balipratipada",
    date(2026, 11, 24): "Prakash Gurpurb Sri Guru Nanak Dev",
    date(2026, 12, 25): "Christmas",
}

# date -> (kind, open, close, description). Overrides weekends and holidays.
# Split DR-drill sessions are recorded with the first open and last close; their daily bar spans both parts.
SPECIAL_SESSIONS: dict[date, tuple[str, time, time, str]] = {
    date(2024, 1, 20): ("special", REGULAR_OPEN, REGULAR_CLOSE, "Saturday regular session (DR drill converted to full session)"),
    date(2024, 3, 2): ("special", time(9, 15), time(12, 30), "Saturday DR-drill session in two parts"),
    date(2024, 5, 18): ("special", time(9, 15), time(12, 30), "Saturday DR-drill session in two parts"),
    date(2024, 11, 1): ("muhurat", time(18, 0), time(19, 0), "Diwali Muhurat trading"),
    date(2025, 2, 1): ("special", REGULAR_OPEN, REGULAR_CLOSE, "Saturday session for Union Budget (NSE/CMTR/65729)"),
    date(2025, 10, 21): ("muhurat", time(13, 45), time(14, 45), "Diwali Muhurat trading"),
    date(2026, 2, 1): ("special", REGULAR_OPEN, REGULAR_CLOSE, "Sunday session for Union Budget (NSE/CMTR/72349)"),
    date(2026, 11, 8): ("muhurat", time(14, 20), time(15, 30), "Diwali Muhurat trading (NSE/CMTR/76941)"),
}

COVERED_YEARS = frozenset({2024, 2025, 2026})

VERSION = "nse-cm-2026.11.27"

SOURCES = (
    "https://nsearchives.nseindia.com/content/circulars/CMTR65587.pdf",
    "https://nsearchives.nseindia.com/content/circulars/CMTR72260.pdf",
    "https://nsearchives.nseindia.com/content/circulars/CMTR72349.pdf",
    "https://nsearchives.nseindia.com/content/circulars/CMTR65729.pdf",
    "https://nsearchives.nseindia.com/content/circulars/CMTR76941.pdf",
    "https://www.nseindia.com/products-services/equity-market-timings-holidays",
)
