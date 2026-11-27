"""Reference market data with provenance.

Instruments, data sources and candles are shared reference data, not tenant-owned. Whether
a source may be shown to users is recorded per source (display_allowed) and enforced by the
API, because licence terms differ between providers (ARCHITECTURE.md §8).
"""
import uuid
from decimal import Decimal

from django.db import models
from django.db.models import F, Q

PRICE = {"max_digits": 18, "decimal_places": 4}


class Instrument(models.Model):
    class Exchange(models.TextChoices):
        NSE = "NSE", "National Stock Exchange of India"

    class Segment(models.TextChoices):
        CASH = "CM", "Cash market (equities)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exchange = models.CharField(max_length=8, choices=Exchange.choices, default=Exchange.NSE)
    segment = models.CharField(max_length=8, choices=Segment.choices, default=Segment.CASH)
    symbol = models.CharField(max_length=32)
    isin = models.CharField(max_length=12, blank=True)
    name = models.CharField(max_length=200)
    tick_size = models.DecimalField(max_digits=10, decimal_places=4, default=Decimal("0.05"))
    lot_size = models.PositiveIntegerField(default=1)
    currency = models.CharField(max_length=3, default="INR")
    active_from = models.DateField(null=True, blank=True)
    active_to = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "instruments"
        ordering = ["symbol"]
        constraints = [
            models.UniqueConstraint(fields=["exchange", "segment", "symbol"], name="uniq_instrument_exchange_segment_symbol"),
            models.CheckConstraint(condition=Q(tick_size__gt=0), name="instrument_tick_size_positive"),
            models.CheckConstraint(condition=Q(lot_size__gt=0), name="instrument_lot_size_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.exchange}:{self.symbol}"


class MarketDataSource(models.Model):
    class State(models.TextChoices):
        ACTIVE = "active", "Active"
        DISABLED = "disabled", "Disabled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(max_length=64, unique=True)
    provider = models.CharField(max_length=100)
    license_reference = models.CharField(max_length=255, blank=True)
    allowed_use = models.TextField(help_text="What the licence permits: display, storage, derived analytics, redistribution.")
    is_live = models.BooleanField(default=False)
    is_synthetic = models.BooleanField(default=False)
    display_allowed = models.BooleanField(default=False)
    retention_days = models.PositiveIntegerField(null=True, blank=True)
    state = models.CharField(max_length=16, choices=State.choices, default=State.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "market_data_sources"
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code


class Candle(models.Model):
    class Interval(models.TextChoices):
        DAY = "1d", "1 day"

    # Integer key: candles are high-volume rows referenced only by their natural key.
    id = models.BigAutoField(primary_key=True)
    source = models.ForeignKey(MarketDataSource, on_delete=models.PROTECT, related_name="candles")
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="candles")
    interval = models.CharField(max_length=8, choices=Interval.choices)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    open = models.DecimalField(**PRICE)
    high = models.DecimalField(**PRICE)
    low = models.DecimalField(**PRICE)
    close = models.DecimalField(**PRICE)
    volume = models.BigIntegerField()
    received_at = models.DateTimeField(help_text="When TradeMind retrieved this bar from the source.")
    is_adjusted = models.BooleanField(default=False)
    quality_flags = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = "candles"
        ordering = ["start_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "instrument", "interval", "start_at"], name="uniq_candle_source_instrument_interval_start"
            ),
            models.CheckConstraint(condition=Q(end_at__gt=F("start_at")), name="candle_end_after_start"),
            models.CheckConstraint(
                condition=Q(open__gt=0) & Q(high__gt=0) & Q(low__gt=0) & Q(close__gt=0), name="candle_prices_positive"
            ),
            models.CheckConstraint(
                condition=Q(high__gte=F("low"))
                & Q(high__gte=F("open"))
                & Q(high__gte=F("close"))
                & Q(low__lte=F("open"))
                & Q(low__lte=F("close")),
                name="candle_ohlc_consistent",
            ),
            models.CheckConstraint(condition=Q(volume__gte=0), name="candle_volume_non_negative"),
        ]

    def __str__(self) -> str:
        return f"{self.instrument} {self.interval} {self.start_at:%Y-%m-%d}"


class CorporateAction(models.Model):
    """Splits and bonuses back-adjust earlier prices in backtests; dividends are recorded only."""

    class Kind(models.TextChoices):
        SPLIT = "split", "Split"
        BONUS = "bonus", "Bonus"
        DIVIDEND = "dividend", "Dividend"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="corporate_actions")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    ex_date = models.DateField()
    old_shares = models.PositiveIntegerField(null=True, blank=True, help_text="Split/bonus: shares before (e.g. 1).")
    new_shares = models.PositiveIntegerField(null=True, blank=True, help_text="Split/bonus: shares after (e.g. 5).")
    cash_amount = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True, help_text="Dividend per share.")
    source = models.CharField(max_length=255, blank=True, help_text="Exchange announcement or data vendor reference.")
    announced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "corporate_actions"
        ordering = ["ex_date"]
        constraints = [
            models.UniqueConstraint(fields=["instrument", "kind", "ex_date"], name="uniq_corporate_action"),
            models.CheckConstraint(
                condition=Q(kind="dividend") | Q(old_shares__isnull=False, new_shares__isnull=False, old_shares__gt=0, new_shares__gt=0),
                name="corporate_action_ratio_required",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.instrument} {self.kind} {self.ex_date}"
