"""TradeMind quantitative package.

Pure, deterministic calculations only: indicators, strategy rules and data validation.
No I/O, no network, no LLM calls. Indicators and strategies arrive in Stage 3
(see ARCHITECTURE.md §4 and §10).
"""

__version__ = "0.1.0"

#: Exchange-local timezone for NSE session dates. Instants are always stored in UTC.
EXCHANGE_TIMEZONE = "Asia/Kolkata"

__all__ = ["EXCHANGE_TIMEZONE", "__version__"]
