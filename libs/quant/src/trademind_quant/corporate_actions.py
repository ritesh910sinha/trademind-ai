"""Split and bonus adjustment of daily bars.

Bars before an ex-date are back-adjusted so prices are comparable across the action:
prices are multiplied by old_shares / new_shares and volumes divided by it.
- Split from face value 10 to 2: 1 old share becomes 5 -> old_shares=1, new_shares=5.
- Bonus 1:1 (one bonus share per share held): 1 becomes 2 -> old_shares=1, new_shares=2.
Dividends do not change prices here; backtest returns are price returns, excluding dividends.
"""
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from .bars import Bar


@dataclass(frozen=True)
class CorporateAction:
    ex_date: date
    kind: str  # "split" | "bonus"
    old_shares: int
    new_shares: int

    def __post_init__(self):
        if self.kind not in {"split", "bonus"}:
            raise ValueError("kind must be 'split' or 'bonus'")
        if self.old_shares <= 0 or self.new_shares <= 0:
            raise ValueError("share counts must be positive")

    @property
    def price_factor(self) -> float:
        return self.old_shares / self.new_shares


def adjust_bars(bars: Sequence[Bar], actions: Sequence[CorporateAction]) -> list[Bar]:
    adjusted = list(bars)
    for action in sorted(actions, key=lambda a: a.ex_date):
        f = action.price_factor
        adjusted = [
            replace(b, open=b.open * f, high=b.high * f, low=b.low * f, close=b.close * f, volume=int(round(b.volume / f)))
            if b.session_date < action.ex_date else b
            for b in adjusted
        ]
    return adjusted
