"""Strategies, risk policies, scan runs, signals, outcomes, evidence and AI analyses.

All tables are tenant-owned and queried through `for_tenant()`. Risk policy versions and
signals are immutable once written: changing a policy creates a new version, and a signal
records the exact policy version, strategy config and evidence it was decided with.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.db.models import Q
from django.utils import timezone

from marketdata.models import Instrument, MarketDataSource
from tenancy.models import Tenant, TenantQuerySet

PRICE = {"max_digits": 18, "decimal_places": 4}
MONEY = {"max_digits": 18, "decimal_places": 2}
PCT = {"max_digits": 6, "decimal_places": 2}
RATIO = {"max_digits": 10, "decimal_places": 4}


class ImmutableError(Exception):
    pass


class StrategyConfig(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=64, help_text="Built-in strategy key, e.g. trend_pullback.")
    version = models.CharField(max_length=16)
    params = models.JSONField(default=dict)
    config_hash = models.CharField(max_length=32)
    label = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "strategies"
        ordering = ["name", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name", "version", "config_hash"], name="uniq_strategy_config"),
        ]

    def __str__(self) -> str:
        return self.label or f"{self.name} v{self.version} [{self.config_hash}]"


class RiskPolicyVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    version = models.PositiveIntegerField()
    capital = models.DecimalField(**MONEY)
    risk_per_trade_pct = models.DecimalField(**PCT)
    max_position_pct = models.DecimalField(**PCT)
    max_open_positions = models.PositiveIntegerField()
    min_reward_risk = models.DecimalField(**PCT)
    max_stop_distance_pct = models.DecimalField(**PCT)
    min_price = models.DecimalField(**MONEY)
    min_avg_turnover = models.DecimalField(**MONEY)
    max_daily_loss_pct = models.DecimalField(**PCT, default=Decimal("2.00"))
    kill_switch = models.BooleanField(default=False)
    change_note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantQuerySet.as_manager()

    LIMIT_FIELDS = (
        "capital", "risk_per_trade_pct", "max_position_pct", "max_open_positions", "min_reward_risk",
        "max_stop_distance_pct", "min_price", "min_avg_turnover", "max_daily_loss_pct", "kill_switch",
    )

    class Meta:
        db_table = "risk_policies"
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "version"], name="uniq_risk_policy_version"),
            models.CheckConstraint(condition=Q(capital__gt=0), name="risk_policy_capital_positive"),
            models.CheckConstraint(condition=Q(risk_per_trade_pct__gt=0) & Q(risk_per_trade_pct__lte=5),
                                   name="risk_policy_risk_pct_range"),
            models.CheckConstraint(condition=Q(max_position_pct__gt=0) & Q(max_position_pct__lte=100),
                                   name="risk_policy_position_pct_range"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableError("Risk policy versions are immutable; create a new version.")
        super().save(*args, **kwargs)

    @property
    def label(self) -> str:
        return f"v{self.version}"

    def to_policy(self):
        from trademind_quant.risk import RiskPolicy

        return RiskPolicy(
            capital=self.capital, risk_per_trade_pct=self.risk_per_trade_pct, max_position_pct=self.max_position_pct,
            max_open_positions=self.max_open_positions, min_reward_risk=self.min_reward_risk,
            max_stop_distance_pct=self.max_stop_distance_pct, min_price=self.min_price,
            min_avg_turnover=self.min_avg_turnover, max_daily_loss_pct=self.max_daily_loss_pct,
            kill_switch=self.kill_switch, version=self.label,
        )


class ScanRun(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    strategy = models.ForeignKey(StrategyConfig, on_delete=models.PROTECT, related_name="runs")
    source = models.ForeignKey(MarketDataSource, on_delete=models.PROTECT, related_name="+")
    risk_policy = models.ForeignKey(RiskPolicyVersion, on_delete=models.PROTECT, related_name="+")
    as_of = models.DateTimeField()
    expected_session = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    counts = models.JSONField(default=dict, blank=True)
    calendar_version = models.CharField(max_length=64, blank=True)
    quant_version = models.CharField(max_length=32, blank=True)
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    error = models.TextField(blank=True)
    triggered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "scan_runs"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "idempotency_key"], condition=Q(idempotency_key__isnull=False),
                                    name="uniq_scan_run_idempotency_key"),
        ]


class Signal(models.Model):
    class Status(models.TextChoices):
        ACCEPTED = "accepted", "Accepted by risk gate"
        REJECTED = "rejected", "Rejected by risk gate"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    scan_run = models.ForeignKey(ScanRun, on_delete=models.CASCADE, related_name="signals")
    strategy = models.ForeignKey(StrategyConfig, on_delete=models.PROTECT, related_name="signals")
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="+")
    session_date = models.DateField()
    side = models.CharField(max_length=8, default="long")
    status = models.CharField(max_length=16, choices=Status.choices)
    entry_reference = models.DecimalField(**PRICE)
    stop = models.DecimalField(**PRICE)
    target = models.DecimalField(**PRICE)
    reward_risk = models.DecimalField(**RATIO)
    quantity = models.PositiveIntegerField(default=0)
    position_value = models.DecimalField(**MONEY, default=Decimal(0))
    risk_amount = models.DecimalField(**MONEY, default=Decimal(0))
    evidence = models.JSONField(default=dict, help_text="Conditions, indicator values and liquidity at decision time.")
    risk_checks = models.JSONField(default=list)
    risk_policy = models.ForeignKey(RiskPolicyVersion, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "signals"
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["scan_run", "instrument"], name="uniq_signal_per_run_instrument"),
            models.CheckConstraint(condition=Q(stop__lt=models.F("entry_reference")) & Q(target__gt=models.F("entry_reference")),
                                   name="signal_levels_ordered"),
            models.CheckConstraint(condition=Q(status="rejected", quantity=0) | Q(status="accepted", quantity__gt=0),
                                   name="signal_quantity_matches_status"),
        ]
        indexes = [models.Index(fields=["tenant", "status", "created_at"], name="signal_tenant_status_idx")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableError("Signals are immutable once decided.")
        super().save(*args, **kwargs)

    def levels(self):
        from trademind_quant.strategies.base import Levels

        return Levels(self.entry_reference, self.stop, self.target)


class SignalOutcome(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    signal = models.OneToOneField(Signal, on_delete=models.CASCADE, related_name="outcome")
    horizon_sessions = models.PositiveIntegerField()
    status = models.CharField(max_length=16)
    sessions_observed = models.PositiveIntegerField(default=0)
    exit_session = models.DateField(null=True, blank=True)
    exit_price = models.DecimalField(**PRICE, null=True, blank=True)
    realized_r = models.DecimalField(**RATIO, null=True, blank=True)
    mfe_r = models.DecimalField(**RATIO, null=True, blank=True)
    mae_r = models.DecimalField(**RATIO, null=True, blank=True)
    evaluated_through = models.DateField(null=True, blank=True)
    evaluated_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "signal_outcomes"


class StrategyEvidenceSnapshot(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    strategy = models.ForeignKey(StrategyConfig, on_delete=models.CASCADE, related_name="evidence_snapshots")
    n = models.PositiveIntegerField()
    wins = models.PositiveIntegerField()
    losses = models.PositiveIntegerField()
    hit_rate = models.DecimalField(**RATIO, null=True, blank=True)
    hit_rate_low = models.DecimalField(**RATIO, null=True, blank=True)
    hit_rate_high = models.DecimalField(**RATIO, null=True, blank=True)
    avg_r = models.DecimalField(**RATIO, null=True, blank=True)
    profit_factor = models.DecimalField(**RATIO, null=True, blank=True)
    max_drawdown_r = models.DecimalField(**RATIO)
    status = models.CharField(max_length=16)
    computed_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "strategy_evidence_snapshots"
        ordering = ["-computed_at"]


class AgentAnalysis(models.Model):
    class Status(models.TextChoices):
        OK = "ok", "OK"
        INVALID = "invalid", "Rejected by validation"
        UNAVAILABLE = "unavailable", "Provider unavailable"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    signal = models.ForeignKey(Signal, on_delete=models.CASCADE, related_name="analyses")
    provider = models.CharField(max_length=32)
    model = models.CharField(max_length=100, blank=True)
    prompt_version = models.CharField(max_length=32)
    schema_version = models.CharField(max_length=32)
    status = models.CharField(max_length=16, choices=Status.choices)
    output = models.JSONField(null=True, blank=True)
    error = models.TextField(blank=True)
    input_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "agent_analyses"
        ordering = ["-created_at"]


class BacktestRun(models.Model):
    class Kind(models.TextChoices):
        BACKTEST = "backtest", "Backtest"
        WALK_FORWARD = "walk_forward", "Walk-forward"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    strategy = models.ForeignKey(StrategyConfig, on_delete=models.PROTECT, related_name="backtests")
    source = models.ForeignKey(MarketDataSource, on_delete=models.PROTECT, related_name="+")
    risk_policy = models.ForeignKey(RiskPolicyVersion, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.BACKTEST)
    start_date = models.DateField()
    end_date = models.DateField()
    config = models.JSONField(default=dict, encoder=DjangoJSONEncoder)
    status = models.CharField(max_length=16, choices=ScanRun.Status.choices, default=ScanRun.Status.QUEUED)
    manifest = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    metrics = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    equity_curve = models.JSONField(default=list, blank=True, encoder=DjangoJSONEncoder)
    trades = models.JSONField(default=list, blank=True, encoder=DjangoJSONEncoder)
    skipped_entries = models.JSONField(default=list, blank=True, encoder=DjangoJSONEncoder)
    folds = models.JSONField(default=list, blank=True, encoder=DjangoJSONEncoder)
    summary = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    error = models.TextField(blank=True)
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    objects = TenantQuerySet.as_manager()

    class Meta:
        db_table = "backtest_runs"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "idempotency_key"], condition=Q(idempotency_key__isnull=False),
                                    name="uniq_backtest_idempotency_key"),
            models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")), name="backtest_dates_ordered"),
        ]
