from django.db import transaction

from .models import Candle, Instrument, MarketDataSource
from .providers.base import ProviderBatch


class InvalidBatchError(ValueError):
    """A provider batch failed validation; nothing from it was stored."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors[:10]))
        self.errors = errors


def validate_batch(batch: ProviderBatch) -> list[str]:
    errors: list[str] = []
    previous = None
    for i, bar in enumerate(batch.bars):
        where = f"bar {i} ({bar.start_at.isoformat()})"
        if bar.start_at.tzinfo is None or bar.end_at.tzinfo is None:
            errors.append(f"{where}: timestamps must be timezone-aware")
        elif bar.end_at <= bar.start_at:
            errors.append(f"{where}: end must be after start")
        if min(bar.open, bar.high, bar.low, bar.close) <= 0:
            errors.append(f"{where}: prices must be positive")
        if bar.high < max(bar.open, bar.close, bar.low) or bar.low > min(bar.open, bar.close):
            errors.append(f"{where}: inconsistent OHLC")
        if bar.volume < 0:
            errors.append(f"{where}: negative volume")
        if previous is not None and bar.start_at.tzinfo is not None and bar.start_at <= previous:
            errors.append(f"{where}: duplicate or out-of-order timestamp")
        previous = bar.start_at if bar.start_at.tzinfo is not None else previous
    return errors


def ingest_batch(batch: ProviderBatch, *, source: MarketDataSource, instrument: Instrument) -> int:
    """Validate a whole batch, then upsert it. Any invalid bar rejects the batch."""
    if batch.source_code != source.code:
        raise InvalidBatchError([f"batch from '{batch.source_code}' does not match source '{source.code}'"])
    if source.state != MarketDataSource.State.ACTIVE:
        raise InvalidBatchError([f"source '{source.code}' is disabled"])
    errors = validate_batch(batch)
    if errors:
        raise InvalidBatchError(errors)

    candles = [
        Candle(
            source=source,
            instrument=instrument,
            interval=batch.interval,
            start_at=bar.start_at,
            end_at=bar.end_at,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=bar.volume,
            received_at=batch.retrieved_at,
            quality_flags=list(bar.quality_flags),
        )
        for bar in batch.bars
    ]
    with transaction.atomic():
        Candle.objects.bulk_create(
            candles,
            update_conflicts=True,
            unique_fields=["source", "instrument", "interval", "start_at"],
            update_fields=["end_at", "open", "high", "low", "close", "volume", "received_at", "quality_flags"],
            batch_size=1000,
        )
    return len(candles)
