"""What happened after a signal: target, stop, expiry, or still pending.

Rules (conservative, deterministic, no look-ahead):
- Only sessions after the signal's session and closed by `as_of` are used.
- Results are measured in R from the reference price (the signal session's close). Real fills,
  costs and slippage are modelled by the Stage 5 backtester, not here.
- A gap through the stop or target exits at that session's open.
- If one bar touches both stop and target, the stop is assumed to have come first.
- After `horizon_sessions` with neither hit, the signal expires at that session's close.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from .bars import Bar, bars_as_of
from .strategies.base import Levels

PENDING = "pending"
TARGET = "target"
STOP = "stop"
EXPIRED = "expired"

Q = Decimal("0.0001")


@dataclass(frozen=True)
class Outcome:
    status: str
    sessions_observed: int
    exit_session: date | None = None
    exit_price: Decimal | None = None
    realized_r: Decimal | None = None
    mfe_r: Decimal | None = None  # maximum favourable excursion, in R
    mae_r: Decimal | None = None  # maximum adverse excursion, in R (positive number)
    evaluated_through: date | None = None

    @property
    def is_final(self) -> bool:
        return self.status != PENDING


def evaluate_outcome(
    levels: Levels,
    signal_session: date,
    bars: Sequence[Bar],
    as_of: datetime,
    *,
    horizon_sessions: int = 10,
) -> Outcome:
    if horizon_sessions < 1:
        raise ValueError("horizon_sessions must be at least 1")
    entry, stop, target = levels.entry_reference, levels.stop, levels.target
    risk = entry - stop
    if risk <= 0:
        raise ValueError("stop must be below the reference price")

    after = [b for b in bars_as_of(bars, as_of) if b.session_date > signal_session][:horizon_sessions]
    if not after:
        return Outcome(PENDING, 0)

    def r(price: Decimal) -> Decimal:
        return ((price - entry) / risk).quantize(Q)

    best = worst = entry
    for i, bar in enumerate(after, start=1):
        o, h, l, c = (Decimal(str(x)) for x in (bar.open, bar.high, bar.low, bar.close))
        best, worst = max(best, h), min(worst, l)
        exit_price, status = None, None
        if o <= stop:
            exit_price, status = o, STOP
        elif o >= target:
            exit_price, status = o, TARGET
        elif l <= stop:
            exit_price, status = stop, STOP
        elif h >= target:
            exit_price, status = target, TARGET
        if status:
            return Outcome(status, i, bar.session_date, exit_price, r(exit_price), r(best), (-r(worst)),
                           bar.session_date)

    last = after[-1]
    if len(after) == horizon_sessions:
        close = Decimal(str(last.close))
        return Outcome(EXPIRED, len(after), last.session_date, close, r(close), r(best), -r(worst), last.session_date)
    return Outcome(PENDING, len(after), mfe_r=r(best), mae_r=-r(worst), evaluated_through=last.session_date)
