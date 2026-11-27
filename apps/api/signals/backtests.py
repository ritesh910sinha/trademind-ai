"""Backtest and walk-forward runs for a tenant's strategy configs."""
import logging
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from trademind_quant.backtest import BacktestConfig, manifest_hash, run_backtest
from trademind_quant.calendar import load_nse_calendar
from trademind_quant.strategies import get_strategy
from trademind_quant.validation import expand_grid, walk_forward

from audit.services import record_audit
from marketdata.quant import historical_universe, load_history

from .models import BacktestRun, ScanRun
from .services import RiskPolicyRequired, current_policy

logger = logging.getLogger(__name__)

MAX_GRID = 12
MAX_YEARS = 3


class BacktestRequestError(ValueError):
    pass


def validate_request(strategy, *, kind: str, start: date, end: date, config: dict) -> dict:
    today = timezone.localdate()
    if end < start:
        raise BacktestRequestError("end must be on or after start")
    if end > today:
        raise BacktestRequestError("end cannot be in the future")
    if (end - start).days > 366 * MAX_YEARS:
        raise BacktestRequestError(f"date range is limited to {MAX_YEARS} years")
    clean = {
        "horizon_sessions": int(config.get("horizon_sessions", 10)),
        "slippage_bps": str(Decimal(str(config.get("slippage_bps", "10")))),
    }
    BacktestConfig(start, end, clean["horizon_sessions"], Decimal(clean["slippage_bps"]))  # validates
    if kind == BacktestRun.Kind.WALK_FORWARD:
        grid = config.get("param_grid") or {}
        if not isinstance(grid, dict) or not grid:
            raise BacktestRequestError("param_grid must be a non-empty object of parameter -> list of values")
        defaults = get_strategy(strategy.name).defaults
        unknown = set(grid) - set(defaults)
        if unknown:
            raise BacktestRequestError(f"unknown parameters in param_grid: {sorted(unknown)}")
        if not all(isinstance(v, list) and v and all(isinstance(x, (int, float)) for x in v) for v in grid.values()):
            raise BacktestRequestError("each param_grid entry must be a non-empty list of numbers")
        combos = expand_grid(grid)
        if len(combos) > MAX_GRID:
            raise BacktestRequestError(f"param_grid has {len(combos)} combinations; the limit is {MAX_GRID}")
        for combo in combos:
            get_strategy(strategy.name, **{**strategy.params, **combo})  # validates parameter types
        clean.update({
            "param_grid": grid,
            "train_sessions": int(config.get("train_sessions", 120)),
            "test_sessions": int(config.get("test_sessions", 40)),
        })
        if clean["train_sessions"] < 40 or clean["test_sessions"] < 20:
            raise BacktestRequestError("train_sessions must be >= 40 and test_sessions >= 20")
    return clean


def create_backtest(tenant, strategy, *, kind, source, start, end, config, user=None, idempotency_key=None):
    if idempotency_key:
        existing = BacktestRun.objects.for_tenant(tenant).filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing, False
    policy = current_policy(tenant)
    if policy is None:
        raise RiskPolicyRequired("Set a risk policy before running backtests; it supplies capital and limits.")
    clean = validate_request(strategy, kind=kind, start=start, end=end, config=config)
    run = BacktestRun.objects.create(tenant=tenant, strategy=strategy, source=source, risk_policy=policy, kind=kind,
                                     start_date=start, end_date=end, config=clean, created_by=user,
                                     idempotency_key=idempotency_key)
    record_audit("backtest.created", tenant=tenant, actor=user, subject=run,
                 metadata={"kind": kind, "start": str(start), "end": str(end)})
    return run, True


def _warmup_start(strategy, start: date) -> date:
    # Calendar days to cover the strategy's lookback plus liquidity history, with room for holidays.
    sessions_needed = strategy.required_bars() + 40
    return start - timedelta(days=int(sessions_needed * 1.6) + 10)


def execute_backtest(run_id) -> BacktestRun:
    run = BacktestRun.objects.select_related("strategy", "source", "risk_policy", "tenant").get(pk=run_id)
    if run.status != ScanRun.Status.QUEUED:
        return run
    run.status, run.started_at = ScanRun.Status.RUNNING, timezone.now()
    run.save(update_fields=["status", "started_at"])
    try:
        _execute(run)
    except Exception as exc:  # noqa: BLE001 - recorded on the run
        logger.exception("Backtest %s failed", run.id)
        run.status, run.error, run.finished_at = ScanRun.Status.FAILED, f"{type(exc).__name__}: {exc}"[:4000], timezone.now()
        run.save(update_fields=["status", "error", "finished_at"])
    return run


def _execute(run: BacktestRun) -> None:
    strategy = get_strategy(run.strategy.name, **run.strategy.params)
    if strategy.config_hash != run.strategy.config_hash:
        raise RuntimeError("Strategy config hash mismatch; refusing to run a changed configuration.")
    calendar = load_nse_calendar()
    # Research ignores the live kill switch; everything else matches the live risk gate.
    policy = replace(run.risk_policy.to_policy(), kill_switch=False)
    instruments = historical_universe(run.start_date, run.end_date)
    universe = load_history(run.source, instruments, start=_warmup_start(strategy, run.start_date), end=run.end_date)
    universe = {s: b for s, b in universe.items() if b}
    ticks = {i.symbol: i.tick_size for i in instruments}
    tradable = {i.symbol: (i.active_from, i.active_to) for i in instruments}
    cfg = run.config

    if run.kind == BacktestRun.Kind.BACKTEST:
        result = run_backtest(
            universe, strategy, calendar, policy,
            BacktestConfig(run.start_date, run.end_date, cfg["horizon_sessions"], Decimal(cfg["slippage_bps"])),
            ticks=ticks, tradable=tradable, data_source=run.source.code,
        )
        run.manifest = {**result.manifest, "manifest_hash": manifest_hash(result.manifest)}
        run.metrics, run.equity_curve, run.trades = result.metrics, result.equity_curve, result.trades
        run.skipped_entries = result.skipped_entries[:500]
    else:
        report = walk_forward(
            universe, strategy.name, cfg["param_grid"], calendar, policy,
            start=run.start_date, end=run.end_date, train_sessions=cfg["train_sessions"],
            test_sessions=cfg["test_sessions"], base_params=run.strategy.params,
            horizon_sessions=cfg["horizon_sessions"], slippage_bps=Decimal(cfg["slippage_bps"]),
            data_source=run.source.code,
        )
        run.folds, run.summary = report.folds, report.summary
        run.manifest = {"engine": "trademind_quant.validation.walk_forward", "strategy": run.strategy.name,
                        "base_params": run.strategy.params, "config": cfg, "calendar_version": calendar.version,
                        "data_source": run.source.code, "universe": sorted(universe)}

    run.status, run.finished_at = ScanRun.Status.SUCCEEDED, timezone.now()
    run.save()
    record_audit("backtest.completed", tenant=run.tenant, subject=run, metadata={"kind": run.kind})
