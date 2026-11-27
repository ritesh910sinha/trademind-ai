"""Paper trading, consent and the trade journal.

Paper trading is simulation only: no broker, no real orders. Ledger entries and consent
records are append-only. Journal entries are personal data held only with the user's
`journal_analytics` consent and erased when it is withdrawn (ARCHITECTURE.md §13.6).
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from marketdata.models import Instrument, MarketDataSource
from signals.models import Signal
from tenancy.models import Tenant, TenantQuerySet

PRICE = {"max_digits": 18, "decimal_places": 4}
MONEY = {"max_digits": 18, "decimal_places": 2}


class AppendOnly(Exception):
    pass


class PaperAccount(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="paper_account")
    source = models.ForeignKey(MarketDataSource, on_delete=models.PROTECT, related_name="+")
    starting_cash = models.DecimalField(**MONEY)
    cash = models.DecimalField(**MONEY)
    slippage_bps = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("10"))
    horizon_sessions = models.PositiveIntegerField(default=10)
    last_processed_session = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "paper_accounts"
        constraints = [models.CheckConstraint(condition=Q(starting_cash__gt=0), name="paper_starting_cash_positive")]


class PaperOrder(models.Model):
    class Side(models.TextChoices):
        BUY = "buy", "Buy"
        SELL = "sell", "Sell"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending (fills at next session open)"
        FILLED = "filled", "Filled"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    account = models.ForeignKey(PaperAccount, on_delete=models.CASCADE, related_name="orders")
    signal = models.ForeignKey(Signal, on_delete=models.PROTECT, null=True, blank=True, related_name="paper_orders")
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="+")
    side = models.CharField(max_length=8, choices=Side.choices)
    quantity = models.PositiveIntegerField()
    stop = models.DecimalField(**PRICE, null=True, blank=True)
    target = models.DecimalField(**PRICE, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    reason = models.CharField(max_length=255, blank=True, help_text="Rejection reason or automatic exit reason.")
    risk_checks = models.JSONField(default=list, blank=True)
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    placed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    placed_at = models.DateTimeField(default=timezone.now)
    fill_session = models.DateField(null=True, blank=True)
    fill_price = models.DecimalField(**PRICE, null=True, blank=True)
    charges = models.DecimalField(**MONEY, default=Decimal(0))

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "paper_orders"
        ordering = ["-placed_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "idempotency_key"], condition=Q(idempotency_key__isnull=False),
                                    name="uniq_paper_order_idempotency_key"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="paper_order_quantity_positive"),
        ]


class PaperPosition(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    account = models.ForeignKey(PaperAccount, on_delete=models.CASCADE, related_name="positions")
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="+")
    signal = models.ForeignKey(Signal, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    entry_order = models.ForeignKey(PaperOrder, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
    avg_price = models.DecimalField(**PRICE)
    stop = models.DecimalField(**PRICE, null=True, blank=True)
    target = models.DecimalField(**PRICE, null=True, blank=True)
    entry_charges = models.DecimalField(**MONEY, default=Decimal(0))
    opened_session = models.DateField()
    sessions_held = models.PositiveIntegerField(default=0)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "paper_positions"
        constraints = [models.UniqueConstraint(fields=["account", "instrument"], name="uniq_paper_position_instrument")]


class PaperTrade(models.Model):
    """A closed round trip: the record of what the simulated position did."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    account = models.ForeignKey(PaperAccount, on_delete=models.CASCADE, related_name="trades")
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="+")
    signal = models.ForeignKey(Signal, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    placed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    setup = models.CharField(max_length=64, blank=True)
    entry_session = models.DateField()
    exit_session = models.DateField()
    entry_price = models.DecimalField(**PRICE)
    exit_price = models.DecimalField(**PRICE)
    quantity = models.PositiveIntegerField()
    planned_quantity = models.PositiveIntegerField(null=True, blank=True)
    stop = models.DecimalField(**PRICE, null=True, blank=True)
    target = models.DecimalField(**PRICE, null=True, blank=True)
    exit_reason = models.CharField(max_length=32)
    holding_sessions = models.PositiveIntegerField()
    gross_pnl = models.DecimalField(**MONEY)
    charges = models.DecimalField(**MONEY)
    net_pnl = models.DecimalField(**MONEY)
    r_multiple = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "paper_trades"
        ordering = ["-exit_session", "-created_at"]


class PaperLedgerEntry(models.Model):
    class Kind(models.TextChoices):
        DEPOSIT = "deposit", "Starting cash"
        BUY = "buy", "Buy"
        SELL = "sell", "Sell"
        CHARGES = "charges", "Charges"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    account = models.ForeignKey(PaperAccount, on_delete=models.CASCADE, related_name="ledger")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    amount = models.DecimalField(**MONEY, help_text="Signed: negative is cash out.")
    balance_after = models.DecimalField(**MONEY)
    order = models.ForeignKey(PaperOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    memo = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "paper_ledger_entries"
        ordering = ["created_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnly("Ledger entries are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnly("Ledger entries are append-only.")


class ConsentRecord(models.Model):
    class Purpose(models.TextChoices):
        JOURNAL_ANALYTICS = "journal_analytics", "Trade journal and personal behaviour insights"
        BROKER_IMPORT = "broker_import", "Importing trades from a broker"
        PRODUCT_IMPROVEMENT = "product_improvement", "Using pseudonymised trade data to improve TradeMind"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    purpose = models.CharField(max_length=32, choices=Purpose.choices)
    granted = models.BooleanField()
    notice_version = models.CharField(max_length=32)
    created_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "consent_records"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnly("Consent records are append-only.")
        super().save(*args, **kwargs)


class JournalEntry(models.Model):
    """User-authored: notes on a paper trade, or a trade made elsewhere."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    paper_trade = models.ForeignKey(PaperTrade, on_delete=models.CASCADE, null=True, blank=True, related_name="journal_entries")
    symbol = models.CharField(max_length=32, blank=True)
    setup = models.CharField(max_length=64, blank=True)
    entry_date = models.DateField(null=True, blank=True)
    exit_date = models.DateField(null=True, blank=True)
    entry_price = models.DecimalField(**PRICE, null=True, blank=True)
    exit_price = models.DecimalField(**PRICE, null=True, blank=True)
    quantity = models.PositiveIntegerField(null=True, blank=True)
    planned_quantity = models.PositiveIntegerField(null=True, blank=True)
    stop = models.DecimalField(**PRICE, null=True, blank=True)
    charges = models.DecimalField(**MONEY, default=Decimal(0))
    notes = models.TextField(blank=True, max_length=5000)
    tags = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "journal_entries"
        ordering = ["-created_at"]
