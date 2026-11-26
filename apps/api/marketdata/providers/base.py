"""Provider adapter contract. Every provider returns bars with explicit provenance."""
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class ProviderBar:
    start_at: datetime
    end_at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    quality_flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderBatch:
    source_code: str
    symbol: str
    interval: str
    retrieved_at: datetime
    bars: tuple[ProviderBar, ...] = field(default_factory=tuple)


class MarketDataProvider(Protocol):
    source_code: str

    def fetch_daily(self, symbol: str, start: date, end: date) -> ProviderBatch: ...
