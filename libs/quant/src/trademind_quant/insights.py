"""Personal behaviour insights from a trader's own closed trades (ARCHITECTURE.md §13.3).

Deterministic statistics only. Every insight reports its sample size, and is withheld
("insufficient_data") below a minimum sample so a handful of trades never reads as a pattern.
Wording describes past behaviour; nothing here recommends a security.

Each trade is a mapping with: entry_date, exit_date (dates), holding_sessions, net_pnl,
gross_pnl, charges, r_multiple, quantity, planned_quantity (optional), stop, exit_price,
exit_reason, setup (strategy name or tag).
"""
from collections.abc import Mapping, Sequence
from statistics import fmean, median

from .evidence import wilson_interval

MIN_SAMPLE = 20
INSUFFICIENT = "insufficient_data"
OK = "ok"


def _f(x) -> float:
    return float(x) if x is not None else 0.0


def _insight(key: str, title: str, n: int, min_sample: int, **values) -> dict:
    if n < min_sample:
        return {"key": key, "title": title, "status": INSUFFICIENT, "sample_size": n, "min_sample": min_sample,
                "message": f"Needs at least {min_sample} closed trades; you have {n}."}
    return {"key": key, "title": title, "status": OK, "sample_size": n, "min_sample": min_sample, **values}


def disposition(trades: Sequence[Mapping], min_sample: int = MIN_SAMPLE) -> dict:
    wins = [t["holding_sessions"] for t in trades if _f(t["net_pnl"]) > 0]
    losses = [t["holding_sessions"] for t in trades if _f(t["net_pnl"]) < 0]
    n = len(wins) + len(losses)
    if n < min_sample or not wins or not losses:
        return _insight("disposition", "Holding losers vs winners", n if wins and losses else min(n, min_sample - 1), min_sample)
    ratio = median(losses) / median(wins) if median(wins) else None
    message = (f"You hold losing trades {ratio:.1f}× as long as winners (median {median(losses):g} vs {median(wins):g} sessions)."
               if ratio else "Winning trades closed within a session.")
    return _insight("disposition", "Holding losers vs winners", n, min_sample, ratio=round(ratio, 2) if ratio else None,
                    median_hold_losers=median(losses), median_hold_winners=median(wins), message=message,
                    flag=bool(ratio and ratio >= 1.5))


def plan_adherence(trades: Sequence[Mapping], min_sample: int = MIN_SAMPLE) -> dict:
    planned = [t for t in trades if t.get("stop") is not None]
    n = len(planned)
    if n < min_sample:
        return _insight("plan_adherence", "Sticking to your stop", n, min_sample)
    beyond = [t for t in planned if _f(t["exit_price"]) < _f(t["stop"]) and t.get("exit_reason") not in ("gap_stop",)]
    oversized = [t for t in planned if t.get("planned_quantity") and t["quantity"] > t["planned_quantity"]]
    share = len(beyond) / n
    return _insight("plan_adherence", "Sticking to your stop", n, min_sample, exits_below_stop=len(beyond),
                    share_below_stop=round(share, 4), oversized_trades=len(oversized),
                    message=f"{len(beyond)} of {n} trades ({share:.0%}) exited below the planned stop without a gap; "
                            f"{len(oversized)} were larger than planned.",
                    flag=share > 0.1 or bool(oversized))


def revenge_sizing(trades: Sequence[Mapping], min_sample: int = MIN_SAMPLE) -> dict:
    ordered = sorted(trades, key=lambda t: (t["entry_date"], t.get("exit_date")))
    after_loss, other = [], []
    for prev, cur in zip(ordered, ordered[1:]):
        size = _f(cur.get("risk_amount") or cur["quantity"])
        (after_loss if _f(prev["net_pnl"]) < 0 else other).append(size)
    n = len(after_loss) + len(other)
    if n < min_sample or not after_loss or not other:
        return _insight("revenge_sizing", "Size after a loss", min(n, min_sample - 1) if not (after_loss and other) else n, min_sample)
    ratio = fmean(after_loss) / fmean(other) if fmean(other) else None
    return _insight("revenge_sizing", "Size after a loss", n, min_sample, ratio=round(ratio, 2) if ratio else None,
                    message=f"After a losing trade your next position is {ratio:.2f}× your usual size." if ratio else "",
                    flag=bool(ratio and ratio >= 1.25))


def setup_expectancy(trades: Sequence[Mapping], min_sample: int = MIN_SAMPLE) -> list[dict]:
    groups: dict[str, list[Mapping]] = {}
    for t in trades:
        groups.setdefault(t.get("setup") or "untagged", []).append(t)
    out = []
    for setup, items in sorted(groups.items()):
        n = len(items)
        title = f"Results for {setup}"
        if n < min_sample:
            out.append(_insight(f"setup:{setup}", title, n, min_sample))
            continue
        wins = sum(1 for t in items if _f(t["net_pnl"]) > 0)
        low, high = wilson_interval(wins, n)
        avg_r = fmean(_f(t["r_multiple"]) for t in items)
        out.append(_insight(f"setup:{setup}", title, n, min_sample, win_rate=round(wins / n, 4),
                            win_rate_low=round(low, 4), win_rate_high=round(high, 4), avg_r=round(avg_r, 4),
                            message=f"{setup}: {wins}/{n} winners ({wins / n:.0%}, likely range {low:.0%}–{high:.0%}), "
                                    f"average {avg_r:+.2f}R per trade.",
                            flag=avg_r < 0))
    return out


def cost_drag(trades: Sequence[Mapping], min_sample: int = MIN_SAMPLE) -> dict:
    n = len(trades)
    if n < min_sample:
        return _insight("cost_drag", "Charges vs profits", n, min_sample)
    charges = sum(_f(t["charges"]) for t in trades)
    gross = sum(_f(t["gross_pnl"]) for t in trades)
    share = charges / abs(gross) if gross else None
    return _insight("cost_drag", "Charges vs profits", n, min_sample, total_charges=round(charges, 2), gross_pnl=round(gross, 2),
                    share=round(share, 4) if share is not None else None,
                    message=f"Charges were ₹{charges:,.0f} against gross P&L of ₹{gross:,.0f}"
                            + (f" ({share:.0%})." if share is not None else "."),
                    flag=bool(share is not None and share > 0.25))


def all_insights(trades: Sequence[Mapping], min_sample: int = MIN_SAMPLE) -> dict:
    return {
        "closed_trades": len(trades),
        "min_sample": min_sample,
        "insights": [disposition(trades, min_sample), plan_adherence(trades, min_sample), revenge_sizing(trades, min_sample),
                     cost_drag(trades, min_sample), *setup_expectancy(trades, min_sample)],
        "note": "Describes your past trades only. Not investment advice.",
    }


__all__ = ["all_insights", "cost_drag", "disposition", "plan_adherence", "revenge_sizing", "setup_expectancy"]
