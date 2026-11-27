"""Performance and exposure statistics for a backtest."""
from collections.abc import Sequence
from datetime import date
from math import sqrt
from statistics import fmean, pstdev

PERIODS_PER_YEAR = 248  # approximate NSE sessions per year


def daily_returns(equity: Sequence[float]) -> list[float]:
    return [equity[i] / equity[i - 1] - 1 for i in range(1, len(equity)) if equity[i - 1] > 0]


def sharpe(returns: Sequence[float], periods: int = PERIODS_PER_YEAR) -> float | None:
    if len(returns) < 2:
        return None
    sd = pstdev(returns)
    return fmean(returns) / sd * sqrt(periods) if sd > 0 else None


def sortino(returns: Sequence[float], periods: int = PERIODS_PER_YEAR) -> float | None:
    if len(returns) < 2:
        return None
    downside = [min(r, 0.0) for r in returns]
    dd = sqrt(sum(x * x for x in downside) / len(downside))
    return fmean(returns) / dd * sqrt(periods) if dd > 0 else None


def max_drawdown(equity: Sequence[float], dates: Sequence[date]) -> tuple[float, int]:
    """(max drawdown as a positive fraction, longest drawdown in sessions)."""
    peak, worst, longest, current = float("-inf"), 0.0, 0, 0
    for value in equity:
        if value >= peak:
            peak, current = value, 0
        else:
            current += 1
            worst = max(worst, (peak - value) / peak)
            longest = max(longest, current)
    return worst, longest


def summarize(equity_curve: Sequence[dict], trades: Sequence[dict], initial_capital: float) -> dict:
    if not equity_curve:
        return {"sessions": 0, "trades": 0}
    eq = [float(p["equity"]) for p in equity_curve]
    dates = [p["session_date"] for p in equity_curve]
    rets = daily_returns([initial_capital, *eq])
    days = (dates[-1] - dates[0]).days or 1
    total_return = eq[-1] / initial_capital - 1
    dd, dd_len = max_drawdown([initial_capital, *eq], dates)
    exposure = fmean(float(p["invested"]) / float(p["equity"]) for p in equity_curve if float(p["equity"]) > 0)

    net = [float(t["net_pnl"]) for t in trades]
    gross_win = sum(x for x in net if x > 0)
    gross_loss = -sum(x for x in net if x < 0)
    charges = sum(float(t["charges"]) for t in trades)
    gross = sum(float(t["gross_pnl"]) for t in trades)
    traded_value = sum(float(t["entry_price"]) * t["quantity"] + float(t["exit_price"]) * t["quantity"] for t in trades)

    def r(x, n=4):
        return None if x is None else round(x, n)

    return {
        "sessions": len(eq),
        "start_equity": round(initial_capital, 2),
        "end_equity": round(eq[-1], 2),
        "total_return": r(total_return),
        "cagr": r((eq[-1] / initial_capital) ** (365.25 / days) - 1) if eq[-1] > 0 else None,
        "volatility": r(pstdev(rets) * sqrt(PERIODS_PER_YEAR)) if len(rets) > 1 else None,
        "sharpe": r(sharpe(rets)),
        "sortino": r(sortino(rets)),
        "max_drawdown": r(dd),
        "max_drawdown_sessions": dd_len,
        "avg_exposure": r(exposure),
        "trades": len(trades),
        "win_rate": r(sum(1 for x in net if x > 0) / len(net)) if net else None,
        "avg_r": r(fmean(float(t["r_multiple"]) for t in trades)) if trades else None,
        "profit_factor": r(gross_win / gross_loss) if gross_loss > 0 else None,
        "expectancy_inr": r(fmean(net), 2) if net else None,
        "avg_holding_sessions": r(fmean(t["holding_sessions"] for t in trades), 2) if trades else None,
        "total_charges_inr": round(charges, 2),
        "charges_share_of_gross": r(charges / abs(gross)) if gross else None,
        "turnover": r(traded_value / initial_capital, 2),
    }
