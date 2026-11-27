"""Deterministic strategy interface.

A strategy looks at bars that had closed by `as_of` (the scanner guarantees this) and returns
a StrategyResult: every condition it checked, the indicator values it used, and, if all
conditions pass, reference price levels. It never sizes positions or places orders; the risk
gate (Stage 4) decides whether a candidate becomes a trade idea.

Cash-equity swing trades are long-only: short selling in the cash market is intraday-only.
"""
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Any, ClassVar

from ..bars import Bar

CANDIDATE = "candidate"
NO_SIGNAL = "no_signal"
INSUFFICIENT_DATA = "insufficient_data"


@dataclass(frozen=True)
class Condition:
    name: str
    passed: bool
    value: float | None
    threshold: str


@dataclass(frozen=True)
class Levels:
    entry_reference: Decimal  # last close; the actual entry is decided later
    stop: Decimal
    target: Decimal

    @property
    def risk_per_share(self) -> Decimal:
        return self.entry_reference - self.stop

    @property
    def reward_to_risk(self) -> Decimal:
        risk = self.risk_per_share
        return (self.target - self.entry_reference) / risk if risk > 0 else Decimal(0)


@dataclass(frozen=True)
class StrategyResult:
    strategy: str
    version: str
    config_hash: str
    session_date: date | None
    status: str
    conditions: tuple[Condition, ...] = ()
    indicators: Mapping[str, float | None] = field(default_factory=dict)
    levels: Levels | None = None
    side: str = "long"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["session_date"] = self.session_date.isoformat() if self.session_date else None
        if self.levels:
            d["levels"] = {k: str(v) for k, v in asdict(self.levels).items()}
        return d


def round_to_tick(price: float, tick: Decimal, *, up: bool) -> Decimal:
    ticks = (Decimal(str(price)) / tick).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR)
    return (ticks * tick).quantize(tick)


class Strategy:
    """Subclasses set name/version/defaults and implement `required_bars` and `_evaluate`."""

    name: ClassVar[str]
    version: ClassVar[str]
    defaults: ClassVar[Mapping[str, Any]]

    def __init__(self, **params: Any):
        unknown = set(params) - set(self.defaults)
        if unknown:
            raise ValueError(f"Unknown parameters for {self.name}: {sorted(unknown)}")
        self.params = {**self.defaults, **params}

    @property
    def config_hash(self) -> str:
        payload = json.dumps({"name": self.name, "version": self.version, "params": self.params}, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()[:16]

    def required_bars(self) -> int:
        raise NotImplementedError

    def evaluate(self, bars: Sequence[Bar], *, tick: Decimal = Decimal("0.05")) -> StrategyResult:
        if len(bars) < self.required_bars():
            return StrategyResult(
                self.name, self.version, self.config_hash,
                bars[-1].session_date if bars else None, INSUFFICIENT_DATA,
            )
        conditions, indicator_values, levels = self._evaluate(bars, tick)
        status = CANDIDATE if conditions and all(c.passed for c in conditions) else NO_SIGNAL
        return StrategyResult(
            self.name, self.version, self.config_hash, bars[-1].session_date, status,
            tuple(conditions), indicator_values, levels if status == CANDIDATE else None,
        )

    def _evaluate(
        self, bars: Sequence[Bar], tick: Decimal
    ) -> tuple[list[Condition], dict[str, float | None], Levels | None]:
        raise NotImplementedError


def describe(strategy: Strategy, as_of: datetime | None = None) -> dict[str, Any]:
    return {
        "name": strategy.name,
        "version": strategy.version,
        "params": dict(strategy.params),
        "config_hash": strategy.config_hash,
        "required_bars": strategy.required_bars(),
        "as_of": as_of.isoformat() if as_of else None,
    }
