"""Out-of-sample and overfitting checks.

- Walk-forward: choose parameters on a training window, judge them only on the following
  test window, roll forward.
- Probabilistic Sharpe ratio (PSR) and deflated Sharpe ratio (DSR), Bailey & López de Prado
  (2012, 2014): the probability that the true Sharpe exceeds a benchmark, where DSR raises the
  benchmark to the Sharpe expected from the best of N trials by luck alone.
- Probability of backtest overfitting (PBO) by combinatorially symmetric cross-validation
  (Bailey, Borwein, López de Prado & Zhu, 2017): how often the in-sample winner ranks below
  the median out of sample.
"""
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations, product
from math import e, log, sqrt
from statistics import NormalDist, fmean, pstdev

from . import metrics
from .backtest import BacktestConfig, BacktestResult, run_backtest
from .bars import Bar
from .calendar import NSECalendar
from .costs import CostModel
from .risk import RiskPolicy
from .strategies import get_strategy

EULER_GAMMA = 0.5772156649015329
_N = NormalDist()


def _moments(returns: Sequence[float]) -> tuple[float, float, float]:
    """(per-period Sharpe, skewness, kurtosis — not excess)."""
    mu, sd = fmean(returns), pstdev(returns)
    if sd == 0:
        return 0.0, 0.0, 3.0
    n = len(returns)
    skew = sum(((r - mu) / sd) ** 3 for r in returns) / n
    kurt = sum(((r - mu) / sd) ** 4 for r in returns) / n
    return mu / sd, skew, kurt


def probabilistic_sharpe_ratio(returns: Sequence[float], benchmark_sr: float = 0.0) -> float | None:
    """Benchmark is a per-period (not annualised) Sharpe ratio."""
    if len(returns) < 3:
        return None
    sr, skew, kurt = _moments(returns)
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if denom <= 0:
        return None
    return _N.cdf((sr - benchmark_sr) * sqrt(len(returns) - 1) / sqrt(denom))


def expected_max_sharpe(trial_sharpes: Sequence[float]) -> float:
    """Expected maximum per-period Sharpe among N trials with no true skill."""
    n = len(trial_sharpes)
    if n < 2:
        return 0.0
    sd = pstdev(trial_sharpes)
    return sd * ((1 - EULER_GAMMA) * _N.inv_cdf(1 - 1 / n) + EULER_GAMMA * _N.inv_cdf(1 - 1 / (n * e)))


def deflated_sharpe_ratio(returns: Sequence[float], trial_sharpes: Sequence[float]) -> float | None:
    return probabilistic_sharpe_ratio(returns, expected_max_sharpe(trial_sharpes))


def _period_sharpe(returns: Sequence[float]) -> float:
    if len(returns) < 2:
        return 0.0
    sd = pstdev(returns)
    return fmean(returns) / sd if sd > 0 else 0.0


def probability_of_backtest_overfitting(
    trial_returns: Mapping[str, Sequence[float]], partitions: int = 8, metric: Callable[[Sequence[float]], float] = _period_sharpe,
) -> dict:
    """CSCV over aligned per-trial return series. Needs at least 2 trials and an even `partitions`."""
    names = sorted(trial_returns)
    if len(names) < 2:
        return {"pbo": None, "reason": "needs at least two trials"}
    if partitions < 2 or partitions % 2:
        raise ValueError("partitions must be an even number >= 2")
    length = min(len(trial_returns[n]) for n in names)
    if length < partitions * 2:
        return {"pbo": None, "reason": "not enough observations for the partitions"}
    size = length // partitions
    blocks = [range(i * size, (i + 1) * size) for i in range(partitions)]

    logits = []
    for chosen in combinations(range(partitions), partitions // 2):
        is_idx = [j for b in chosen for j in blocks[b]]
        oos_idx = [j for b in range(partitions) if b not in chosen for j in blocks[b]]
        is_scores = {n: metric([trial_returns[n][j] for j in is_idx]) for n in names}
        oos_scores = {n: metric([trial_returns[n][j] for j in oos_idx]) for n in names}
        best = max(names, key=lambda n: (is_scores[n], n))
        rank = sorted(names, key=lambda n: (oos_scores[n], n)).index(best) + 1  # 1 = worst
        omega = rank / (len(names) + 1)
        logits.append(log(omega / (1 - omega)))
    return {
        "pbo": round(sum(1 for x in logits if x <= 0) / len(logits), 4),
        "combinations": len(logits),
        "partitions": partitions,
        "trials": len(names),
    }


@dataclass
class WalkForwardReport:
    folds: list[dict] = field(default_factory=list)
    oos_returns: list[float] = field(default_factory=list)
    trial_sharpes: list[float] = field(default_factory=list)
    summary: dict = field(default_factory=dict)


def expand_grid(grid: Mapping[str, Sequence]) -> list[dict]:
    keys = sorted(grid)
    return [dict(zip(keys, values)) for values in product(*(grid[k] for k in keys))]


def walk_forward(
    universe: Mapping[str, Sequence[Bar]],
    strategy_name: str,
    param_grid: Mapping[str, Sequence],
    calendar: NSECalendar,
    policy: RiskPolicy,
    *,
    start: date,
    end: date,
    train_sessions: int,
    test_sessions: int,
    base_params: Mapping | None = None,
    costs: CostModel | None = None,
    horizon_sessions: int = 10,
    slippage_bps=None,
    pbo_partitions: int = 8,
    data_source: str = "unspecified",
) -> WalkForwardReport:
    candidates = [{**(base_params or {}), **g} for g in expand_grid(param_grid)] or [dict(base_params or {})]
    sessions = [s.session_date for s in calendar.sessions(start, end)]
    if len(sessions) < train_sessions + test_sessions:
        raise ValueError("date range is shorter than one train + test window")
    extra = {} if slippage_bps is None else {"slippage_bps": slippage_bps}

    def backtest(params: Mapping, a: date, b: date) -> BacktestResult:
        cfg = BacktestConfig(a, b, horizon_sessions=horizon_sessions, **extra)
        return run_backtest(universe, get_strategy(strategy_name, **params), calendar, policy, cfg, costs=costs,
                            data_source=data_source)

    report = WalkForwardReport()
    i = 0
    while i + train_sessions + test_sessions <= len(sessions):
        train = (sessions[i], sessions[i + train_sessions - 1])
        test = (sessions[i + train_sessions], sessions[i + train_sessions + test_sessions - 1])
        scored = []
        for params in candidates:
            res = backtest(params, *train)
            score = metrics.sharpe(res.daily_returns()) or float("-inf")
            scored.append((score, params, res))
            report.trial_sharpes.append(_period_sharpe(res.daily_returns()))
        best_score, best_params, best_train = max(scored, key=lambda x: (x[0], sorted(x[1].items()).__repr__()))
        oos = backtest(best_params, *test)
        report.oos_returns.extend(oos.daily_returns())
        report.folds.append({
            "train": [str(train[0]), str(train[1])], "test": [str(test[0]), str(test[1])],
            "chosen_params": best_params,
            "in_sample": {k: best_train.metrics.get(k) for k in ("sharpe", "total_return", "trades", "max_drawdown")},
            "out_of_sample": {k: oos.metrics.get(k) for k in ("sharpe", "total_return", "trades", "max_drawdown", "win_rate", "avg_r")},
        })
        i += test_sessions

    full = {repr(sorted(p.items())): backtest(p, start, end).daily_returns() for p in candidates}
    pbo = probability_of_backtest_overfitting(full, partitions=pbo_partitions)
    oos_positive = sum(1 for f in report.folds if (f["out_of_sample"]["total_return"] or 0) > 0)
    report.summary = {
        "folds": len(report.folds),
        "trials": len(report.trial_sharpes),
        "candidates": len(candidates),
        "oos_sharpe": round(metrics.sharpe(report.oos_returns), 4) if metrics.sharpe(report.oos_returns) is not None else None,
        "oos_folds_positive": oos_positive,
        "psr": _round(probabilistic_sharpe_ratio(report.oos_returns)),
        "dsr": _round(deflated_sharpe_ratio(report.oos_returns, report.trial_sharpes)),
        "pbo": pbo,
        "interpretation": "DSR near 1 and PBO well below 0.5 suggest the result is not just selection luck; "
                          "with few trades or folds these numbers are unreliable.",
    }
    return report


def _round(x: float | None, n: int = 4) -> float | None:
    return None if x is None else round(x, n)
