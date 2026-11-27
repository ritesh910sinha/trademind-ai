"""TradeMind quantitative package.

Pure, deterministic calculations only: trading calendar, data validation, indicators,
strategy rules and scanning. No I/O, no network, no LLM calls.
"""

__version__ = "0.2.0"

#: Exchange-local timezone for NSE session dates. Instants are always stored in UTC.
EXCHANGE_TIMEZONE = "Asia/Kolkata"

__all__ = ["EXCHANGE_TIMEZONE", "__version__"]
