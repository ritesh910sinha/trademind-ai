"""Deterministic risk gate and position sizing.

Every check is evaluated (no short-circuit) so a rejection lists every reason. A candidate is
accepted only if all checks pass. Nothing outside this module, including any AI output, can
change a decision. Amounts are Decimal rupees; quantities are whole shares (lot size 1 for
cash equities unless stated).
"""
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal

from .strategies.base import Levels

D = Decimal


@dataclass(frozen=True)
class RiskPolicy:
    capital: Decimal
    risk_per_trade_pct: Decimal = D("1.0")
    max_position_pct: Decimal = D("20")
    max_open_positions: int = 5
    min_reward_risk: Decimal = D("1.5")
    max_stop_distance_pct: Decimal = D("10")
    min_price: Decimal = D("20")
    min_avg_turnover: Decimal = D("10000000")  # ₹1 crore average daily traded value
    max_daily_loss_pct: Decimal = D("2")  # stop new entries after realised losses of 2% of capital in a session
    kill_switch: bool = False
    version: str = "unversioned"

    def __post_init__(self):
        if self.capital <= 0:
            raise ValueError("capital must be positive")
        if not D(0) < self.risk_per_trade_pct <= D(5):
            raise ValueError("risk_per_trade_pct must be in (0, 5]")
        if not D(0) < self.max_position_pct <= D(100):
            raise ValueError("max_position_pct must be in (0, 100]")
        if self.max_open_positions < 1:
            raise ValueError("max_open_positions must be at least 1")
        if not D(0) < self.max_daily_loss_pct <= D(100):
            raise ValueError("max_daily_loss_pct must be in (0, 100]")


@dataclass(frozen=True)
class PortfolioState:
    open_positions: int = 0
    held_symbols: frozenset[str] = field(default_factory=frozenset)
    available_cash: Decimal | None = None  # None: use policy capital
    realized_pnl_today: Decimal = D(0)  # net realised P&L in the current session (negative = loss)

    def with_position(self, symbol: str, cost: Decimal, capital: Decimal) -> "PortfolioState":
        cash = (self.available_cash if self.available_cash is not None else capital) - cost
        return PortfolioState(self.open_positions + 1, self.held_symbols | {symbol}, cash, self.realized_pnl_today)


@dataclass(frozen=True)
class RiskCheck:
    name: str
    passed: bool
    value: str
    limit: str


@dataclass(frozen=True)
class RiskDecision:
    accepted: bool
    quantity: int
    position_value: Decimal
    risk_amount: Decimal
    checks: tuple[RiskCheck, ...]
    policy_version: str

    @property
    def reasons(self) -> list[str]:
        return [c.name for c in self.checks if not c.passed]

    def to_dict(self) -> dict:
        return {
            "accepted": self.accepted,
            "quantity": self.quantity,
            "position_value": str(self.position_value),
            "risk_amount": str(self.risk_amount),
            "policy_version": self.policy_version,
            "checks": [c.__dict__ for c in self.checks],
        }


def _floor_lot(qty: Decimal, lot_size: int) -> int:
    whole = int(qty.to_integral_value(rounding=ROUND_FLOOR))
    return (whole // lot_size) * lot_size if whole > 0 else 0


def average_turnover(closes: Iterable[float], volumes: Iterable[int]) -> Decimal | None:
    pairs = [(D(str(c)), D(v)) for c, v in zip(closes, volumes)]
    if not pairs:
        return None
    return (sum(c * v for c, v in pairs) / len(pairs)).quantize(D("1"))


def evaluate(
    symbol: str,
    levels: Levels | None,
    policy: RiskPolicy,
    state: PortfolioState,
    *,
    avg_turnover: Decimal | None,
    lot_size: int = 1,
) -> RiskDecision:
    checks: list[RiskCheck] = []

    def check(name: str, passed: bool, value, limit) -> None:
        checks.append(RiskCheck(name, bool(passed), str(value), str(limit)))

    check("kill_switch_off", not policy.kill_switch, "engaged" if policy.kill_switch else "off", "off")
    loss_limit = (policy.capital * policy.max_daily_loss_pct / 100).quantize(D("0.01"))
    check("daily_loss_limit", state.realized_pnl_today > -loss_limit, state.realized_pnl_today, f"> -{loss_limit}")
    check("has_price_levels", levels is not None, "present" if levels else "missing", "entry, stop and target")
    if levels is None:
        return RiskDecision(False, 0, D(0), D(0), tuple(checks), policy.version)

    entry, stop = levels.entry_reference, levels.stop
    risk_per_share = entry - stop
    stop_pct = (risk_per_share / entry * 100).quantize(D("0.01")) if entry > 0 else D(0)
    rr = levels.reward_to_risk.quantize(D("0.01"))
    cash = state.available_cash if state.available_cash is not None else policy.capital

    check("stop_below_entry", risk_per_share > 0, risk_per_share, "> 0")
    check("reward_to_risk", rr >= policy.min_reward_risk, rr, f">= {policy.min_reward_risk}")
    check("stop_distance", stop_pct <= policy.max_stop_distance_pct, f"{stop_pct}%", f"<= {policy.max_stop_distance_pct}%")
    check("min_price", entry >= policy.min_price, entry, f">= {policy.min_price}")
    check("liquidity", avg_turnover is not None and avg_turnover >= policy.min_avg_turnover,
          avg_turnover if avg_turnover is not None else "unknown", f">= {policy.min_avg_turnover}")
    check("not_already_held", symbol not in state.held_symbols, symbol in state.held_symbols, "False")
    check("open_positions", state.open_positions < policy.max_open_positions, state.open_positions,
          f"< {policy.max_open_positions}")

    quantity = 0
    if risk_per_share > 0 and entry > 0:
        risk_budget = policy.capital * policy.risk_per_trade_pct / 100
        by_risk = risk_budget / risk_per_share
        by_position = policy.capital * policy.max_position_pct / 100 / entry
        by_cash = max(cash, D(0)) / entry
        quantity = _floor_lot(min(by_risk, by_position, by_cash), lot_size)
    check("quantity_at_least_one_lot", quantity >= lot_size, quantity, f">= {lot_size}")

    position_value = (entry * quantity).quantize(D("0.01"))
    risk_amount = (risk_per_share * quantity).quantize(D("0.01")) if risk_per_share > 0 else D(0)
    accepted = all(c.passed for c in checks)
    return RiskDecision(accepted, quantity if accepted else 0, position_value if accepted else D(0),
                        risk_amount if accepted else D(0), tuple(checks), policy.version)
