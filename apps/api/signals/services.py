"""Scan execution, risk decisions, outcome tracking and strategy evidence."""
import logging
from datetime import datetime
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from trademind_quant import __version__ as QUANT_VERSION
from trademind_quant import risk as quant_risk
from trademind_quant.calendar import load_nse_calendar
from trademind_quant.evidence import summarize
from trademind_quant.outcomes import evaluate_outcome
from trademind_quant.scanner import scan
from trademind_quant.strategies import CANDIDATE, get_strategy

from audit.services import enqueue_outbox, record_audit
from marketdata.models import Candle, Instrument
from marketdata.quant import candle_to_bar, load_universe

from . import ai
from .models import RiskPolicyVersion, ScanRun, Signal, SignalOutcome, StrategyConfig, StrategyEvidenceSnapshot

logger = logging.getLogger(__name__)

TURNOVER_SESSIONS = 20
OUTCOME_HORIZON = 10


class RiskPolicyRequired(Exception):
    pass


def current_policy(tenant) -> RiskPolicyVersion | None:
    return RiskPolicyVersion.objects.for_tenant(tenant).order_by("-version").first()


@transaction.atomic
def create_policy_version(tenant, *, user=None, note: str = "", **limits) -> RiskPolicyVersion:
    previous = current_policy(tenant)
    values = {f: getattr(previous, f) for f in RiskPolicyVersion.LIMIT_FIELDS} if previous else {}
    values.update({k: v for k, v in limits.items() if k in RiskPolicyVersion.LIMIT_FIELDS})
    for f in RiskPolicyVersion.LIMIT_FIELDS:
        model_field = RiskPolicyVersion._meta.get_field(f)
        if f not in values and model_field.has_default():
            values[f] = model_field.get_default()
    missing = [f for f in RiskPolicyVersion.LIMIT_FIELDS if f not in values]
    if missing:
        raise ValueError(f"Missing risk limits: {missing}")
    # Validate with the same rules the risk gate uses.
    quant_risk.RiskPolicy(**{f: values[f] for f in RiskPolicyVersion.LIMIT_FIELDS})
    policy = RiskPolicyVersion.objects.create(
        tenant=tenant, version=(previous.version + 1) if previous else 1, created_by=user, change_note=note[:200], **values,
    )
    record_audit("risk.policy_changed", tenant=tenant, actor=user, subject=policy,
                 metadata={"version": policy.version, "kill_switch": policy.kill_switch, "note": note[:200]})
    return policy


def open_exposure(tenant) -> quant_risk.PortfolioState:
    """Accepted signals whose outcome is not final count as open positions (until Stage 5's paper ledger)."""
    open_signals = (
        Signal.objects.for_tenant(tenant)
        .filter(status=Signal.Status.ACCEPTED)
        .filter(Q(outcome__isnull=True) | Q(outcome__status="pending"))
        .select_related("instrument")
    )
    held = frozenset(s.instrument.symbol for s in open_signals)
    committed = sum((s.position_value for s in open_signals), Decimal(0))
    policy = current_policy(tenant)
    cash = (policy.capital - committed) if policy else None
    return quant_risk.PortfolioState(open_positions=len(held), held_symbols=held, available_cash=cash)


def create_scan_run(tenant, strategy: StrategyConfig, *, source, as_of: datetime, user=None,
                    idempotency_key: str | None = None) -> tuple[ScanRun, bool]:
    """Returns (run, created). Reusing an idempotency key returns the original run."""
    if idempotency_key:
        existing = ScanRun.objects.for_tenant(tenant).filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing, False
    policy = current_policy(tenant)
    if policy is None:
        raise RiskPolicyRequired("Set a risk policy before running scans.")
    run = ScanRun.objects.create(tenant=tenant, strategy=strategy, source=source, risk_policy=policy, as_of=as_of,
                                 idempotency_key=idempotency_key, triggered_by=user)
    record_audit("scan_run.created", tenant=tenant, actor=user, subject=run,
                 metadata={"strategy": str(strategy), "as_of": as_of.isoformat()})
    return run, True


def execute_scan_run(run_id) -> ScanRun:
    run = ScanRun.objects.select_related("strategy", "source", "risk_policy", "tenant").get(pk=run_id)
    if run.status != ScanRun.Status.QUEUED:
        return run  # already executed (task retried or delivered twice)
    run.status, run.started_at = ScanRun.Status.RUNNING, timezone.now()
    run.save(update_fields=["status", "started_at"])
    try:
        _execute(run)
    except Exception as exc:  # noqa: BLE001 - recorded on the run
        logger.exception("Scan run %s failed", run.id)
        run.status, run.error, run.finished_at = ScanRun.Status.FAILED, f"{type(exc).__name__}: {exc}"[:4000], timezone.now()
        run.save(update_fields=["status", "error", "finished_at"])
        record_audit("scan_run.failed", tenant=run.tenant, subject=run, metadata={"error": run.error[:500]})
        return run

    signals = list(run.signals.select_related("instrument", "strategy", "scan_run__source"))
    for signal in signals:
        ai.explain_signal(signal)
    return run


def _execute(run: ScanRun) -> None:
    strategy = get_strategy(run.strategy.name, **run.strategy.params)
    if strategy.config_hash != run.strategy.config_hash:
        raise RuntimeError("Strategy config hash mismatch; refusing to run a changed configuration.")
    calendar = load_nse_calendar()
    instruments = list(Instrument.objects.all().order_by("symbol"))
    lookback = max(strategy.required_bars(), TURNOVER_SESSIONS) + 10
    universe = load_universe(run.source, instruments, as_of=run.as_of, lookback=lookback)
    report = scan(universe, strategy, run.as_of, calendar, ticks={i.symbol: i.tick_size for i in instruments})

    by_symbol = {i.symbol: i for i in instruments}
    policy = run.risk_policy.to_policy()
    state = open_exposure(run.tenant)
    counts = report.counts()
    accepted = rejected = 0

    with transaction.atomic():
        for outcome in report.candidates:
            result = outcome.result
            if result.levels is None:
                counts["candidate_without_levels"] = counts.get("candidate_without_levels", 0) + 1
                continue
            bars = universe[outcome.symbol][-TURNOVER_SESSIONS:]
            turnover = quant_risk.average_turnover([b.close for b in bars], [b.volume for b in bars])
            decision = quant_risk.evaluate(outcome.symbol, result.levels, policy, state, avg_turnover=turnover)
            Signal.objects.create(
                tenant=run.tenant, scan_run=run, strategy=run.strategy, instrument=by_symbol[outcome.symbol],
                session_date=result.session_date, side=result.side,
                status=Signal.Status.ACCEPTED if decision.accepted else Signal.Status.REJECTED,
                entry_reference=result.levels.entry_reference, stop=result.levels.stop, target=result.levels.target,
                reward_risk=result.levels.reward_to_risk.quantize(Decimal("0.0001")),
                quantity=decision.quantity, position_value=decision.position_value, risk_amount=decision.risk_amount,
                evidence={
                    "conditions": [c.__dict__ for c in result.conditions],
                    "indicators": result.indicators,
                    "avg_turnover": str(turnover) if turnover is not None else None,
                },
                risk_checks=[c.__dict__ for c in decision.checks], risk_policy=run.risk_policy,
            )
            if decision.accepted:
                accepted += 1
                state = state.with_position(outcome.symbol, decision.position_value, policy.capital)
            else:
                rejected += 1

        counts.update({"signals_accepted": accepted, "signals_rejected": rejected})
        run.status, run.counts, run.finished_at = ScanRun.Status.SUCCEEDED, counts, timezone.now()
        run.expected_session, run.calendar_version, run.quant_version = report.expected_session, report.calendar_version, QUANT_VERSION
        run.save(update_fields=["status", "counts", "finished_at", "expected_session", "calendar_version", "quant_version"])
        record_audit("scan_run.completed", tenant=run.tenant, subject=run, metadata=counts)
        enqueue_outbox("signals.created", {"scan_run": str(run.id), "accepted": accepted, "rejected": rejected},
                       tenant=run.tenant)


def evaluate_outcomes(*, as_of: datetime | None = None, tenant=None, horizon: int = OUTCOME_HORIZON) -> int:
    """Update outcomes for every signal (accepted or rejected) that is not final yet."""
    as_of = as_of or timezone.now()
    signals = Signal.objects.filter(Q(outcome__isnull=True) | Q(outcome__status="pending")).select_related(
        "scan_run__source", "instrument", "tenant")
    if tenant is not None:
        signals = signals.filter(tenant=tenant)
    updated = 0
    for signal in signals:
        candles = Candle.objects.filter(
            source=signal.scan_run.source, instrument=signal.instrument, interval=Candle.Interval.DAY,
            start_at__date__gte=signal.session_date, end_at__lte=as_of,
        ).order_by("start_at")[: horizon + 5]
        bars = [candle_to_bar(c) for c in candles]
        result = evaluate_outcome(signal.levels(), signal.session_date, bars, as_of, horizon_sessions=horizon)
        SignalOutcome.objects.update_or_create(
            signal=signal,
            defaults=dict(
                tenant=signal.tenant, horizon_sessions=horizon, status=result.status,
                sessions_observed=result.sessions_observed, exit_session=result.exit_session,
                exit_price=result.exit_price, realized_r=result.realized_r, mfe_r=result.mfe_r, mae_r=result.mae_r,
                evaluated_through=result.evaluated_through, evaluated_at=timezone.now(),
            ),
        )
        updated += 1
    return updated


def refresh_evidence(strategy: StrategyConfig) -> StrategyEvidenceSnapshot:
    finals = (
        SignalOutcome.objects.for_tenant(strategy.tenant)
        .filter(signal__strategy=strategy, realized_r__isnull=False)
        .exclude(status="pending")
        .order_by("exit_session", "signal__created_at")
        .values_list("realized_r", flat=True)
    )
    s = summarize(list(finals))
    return StrategyEvidenceSnapshot.objects.create(
        tenant=strategy.tenant, strategy=strategy, n=s.n, wins=s.wins, losses=s.losses, hit_rate=s.hit_rate,
        hit_rate_low=s.hit_rate_low, hit_rate_high=s.hit_rate_high, avg_r=s.avg_r, profit_factor=s.profit_factor,
        max_drawdown_r=s.max_drawdown_r, status=s.status,
    )


def refresh_all_evidence() -> int:
    count = 0
    for strategy in StrategyConfig.objects.filter(signals__isnull=False).distinct():
        refresh_evidence(strategy)
        count += 1
    return count
