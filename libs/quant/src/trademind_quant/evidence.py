"""Strategy evidence: how a strategy's signals actually turned out (ARCHITECTURE.md §13.4).

Simple, transparent statistics over final outcomes in R. Multiple-testing corrections
(deflated Sharpe, probability of backtest overfitting) need the full set of tried variants
and arrive with the Stage 5 backtester.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import sqrt

INCUBATING = "incubating"
ACTIVE = "active"
UNDER_REVIEW = "under_review"

Q = Decimal("0.0001")


@dataclass(frozen=True)
class EvidenceSummary:
    n: int
    wins: int
    losses: int
    hit_rate: Decimal | None
    hit_rate_low: Decimal | None  # Wilson 95% interval
    hit_rate_high: Decimal | None
    avg_r: Decimal | None  # expectancy per signal, in R
    profit_factor: Decimal | None
    max_drawdown_r: Decimal
    status: str


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def summarize(realized_r: Sequence[Decimal], *, min_sample: int = 30) -> EvidenceSummary:
    """`realized_r` must be in chronological order of exit."""
    n = len(realized_r)
    wins = sum(1 for x in realized_r if x > 0)
    losses = sum(1 for x in realized_r if x < 0)

    peak = cum = Decimal(0)
    max_dd = Decimal(0)
    for x in realized_r:
        cum += x
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)

    if n == 0:
        return EvidenceSummary(0, 0, 0, None, None, None, None, None, Decimal(0), INCUBATING)

    gross_win = sum((x for x in realized_r if x > 0), Decimal(0))
    gross_loss = -sum((x for x in realized_r if x < 0), Decimal(0))
    avg = (sum(realized_r, Decimal(0)) / n).quantize(Q)
    low, high = wilson_interval(wins, n)

    if n < min_sample:
        status = INCUBATING
    elif avg <= 0:
        status = UNDER_REVIEW
    else:
        status = ACTIVE

    return EvidenceSummary(
        n=n,
        wins=wins,
        losses=losses,
        hit_rate=(Decimal(wins) / n).quantize(Q),
        hit_rate_low=Decimal(str(round(low, 4))),
        hit_rate_high=Decimal(str(round(high, 4))),
        avg_r=avg,
        profit_factor=(gross_win / gross_loss).quantize(Q) if gross_loss > 0 else None,
        max_drawdown_r=max_dd.quantize(Q),
        status=status,
    )
