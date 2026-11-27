"""Event-driven daily backtester for long-only swing strategies on NSE cash equities.

Timeline for each exchange session (no look-ahead):
1. Open: fill entries queued at the previous close, at the open plus slippage. Skip if the open
   has already gapped through the stop or target. Size with the same risk gate used live,
   against current equity, cash and open positions.
2. Intraday: exits for open positions. Gap through stop/target at the open exits at the open;
   a bar touching both stop and target counts as a stop; positions held `horizon_sessions`
   exit at the close. Exits pay slippage.
3. Close: mark to market, then run the strategy on bars closed by this session and queue new
   candidates for the next open (best reward-to-risk first).
Remaining positions are closed at the last close. Every fill pays Indian delivery charges.
"""
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from decimal import Decimal

from . import __version__ as QUANT_VERSION
from . import metrics, risk
from .bars import Bar, validate_bars
from .calendar import NSECalendar
from .costs import CostModel, apply_slippage
from .strategies.base import CANDIDATE, Levels, Strategy

D = Decimal
TURNOVER_SESSIONS = 20


@dataclass(frozen=True)
class BacktestConfig:
    start: date
    end: date
    horizon_sessions: int = 10
    slippage_bps: Decimal = D("10")

    def __post_init__(self):
        if self.end < self.start:
            raise ValueError("end must be on or after start")
        if self.horizon_sessions < 1:
            raise ValueError("horizon_sessions must be at least 1")
        if not D(0) <= self.slippage_bps <= D(500):
            raise ValueError("slippage_bps must be between 0 and 500")


@dataclass
class _Position:
    symbol: str
    signal_session: date
    entry_session: date
    entry_price: Decimal
    quantity: int
    stop: Decimal
    target: Decimal
    entry_charges: Decimal
    held: int = 0


@dataclass
class BacktestResult:
    trades: list[dict] = field(default_factory=list)
    equity_curve: list[dict] = field(default_factory=list)
    skipped_entries: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    manifest: dict = field(default_factory=dict)

    def daily_returns(self) -> list[float]:
        start = float(self.manifest["policy"]["capital"])
        return metrics.daily_returns([start, *[float(p["equity"]) for p in self.equity_curve]])


def data_fingerprint(universe: Mapping[str, Sequence[Bar]]) -> str:
    h = hashlib.sha256()
    for symbol in sorted(universe):
        h.update(symbol.encode())
        for b in universe[symbol]:
            h.update(f"{b.session_date}|{b.open!r}|{b.high!r}|{b.low!r}|{b.close!r}|{b.volume}".encode())
    return h.hexdigest()


def run_backtest(
    universe: Mapping[str, Sequence[Bar]],
    strategy: Strategy,
    calendar: NSECalendar,
    policy: risk.RiskPolicy,
    config: BacktestConfig,
    *,
    costs: CostModel | None = None,
    ticks: Mapping[str, Decimal] | None = None,
    tradable: Mapping[str, tuple[date | None, date | None]] | None = None,
    data_source: str = "unspecified",
) -> BacktestResult:
    costs = costs or CostModel()
    ticks = ticks or {}
    slip = config.slippage_bps

    excluded: dict[str, str] = {}
    by_date: dict[str, dict[date, Bar]] = {}
    series: dict[str, list[Bar]] = {}
    for symbol, bars in universe.items():
        report = validate_bars(bars)
        if not report.ok:
            excluded[symbol] = "; ".join(report.errors[:2])
            continue
        series[symbol] = list(bars)
        by_date[symbol] = {b.session_date: b for b in bars}
    index_of = {s: {b.session_date: i for i, b in enumerate(series[s])} for s in series}

    def can_enter(symbol: str, day: date) -> bool:
        if not tradable or symbol not in tradable:
            return True
        start, end = tradable[symbol]
        return (start is None or day >= start) and (end is None or day <= end)

    sessions = calendar.sessions(config.start, config.end)
    result = BacktestResult()
    cash = policy.capital
    positions: dict[str, _Position] = {}
    pending: list[tuple[str, Levels, date]] = []
    last_close: dict[str, float] = {}
    window = strategy.required_bars()

    def close_position(pos: _Position, day: date, price: Decimal, reason: str) -> None:
        nonlocal cash
        charges = costs.sell(price, pos.quantity)
        cash += price * pos.quantity - charges.total
        gross = (price - pos.entry_price) * pos.quantity
        total_charges = pos.entry_charges + charges.total
        risk_per_share = pos.entry_price - pos.stop
        result.trades.append({
            "symbol": pos.symbol, "signal_session": pos.signal_session, "entry_session": pos.entry_session,
            "entry_price": pos.entry_price, "exit_session": day, "exit_price": price, "quantity": pos.quantity,
            "stop": pos.stop, "target": pos.target, "exit_reason": reason, "holding_sessions": pos.held,
            "gross_pnl": gross.quantize(D("0.01")), "charges": total_charges, "net_pnl": (gross - total_charges).quantize(D("0.01")),
            "r_multiple": ((price - pos.entry_price) / risk_per_share).quantize(D("0.0001")) if risk_per_share > 0 else D(0),
        })
        del positions[pos.symbol]

    for session in sessions:
        day = session.session_date
        equity_before = cash + sum((D(str(last_close.get(p.symbol, p.entry_price))) * p.quantity for p in positions.values()), D(0))

        # 1. Entries at the open.
        entered_today: set[str] = set()
        for symbol, levels, signal_day in pending:
            bar = by_date.get(symbol, {}).get(day)
            skip = None
            if bar is None:
                skip = "no_bar"
            elif symbol in positions:
                skip = "already_held"
            elif D(str(bar.open)) <= levels.stop:
                skip = "gap_below_stop"
            elif D(str(bar.open)) >= levels.target:
                skip = "gap_above_target"
            if skip:
                result.skipped_entries.append({"symbol": symbol, "session": day, "reason": skip})
                continue
            tick = ticks.get(symbol, D("0.05"))
            fill = apply_slippage(bar.open, slip, buy=True, tick=tick)
            fill_levels = Levels(fill, levels.stop, levels.target)
            i = index_of[symbol][signal_day]
            hist = series[symbol][max(0, i - TURNOVER_SESSIONS + 1): i + 1]
            turnover = risk.average_turnover([b.close for b in hist], [b.volume for b in hist])
            state = risk.PortfolioState(len(positions), frozenset(positions), cash)
            decision = risk.evaluate(symbol, fill_levels, replace(policy, capital=max(equity_before, D("0.01"))), state,
                                     avg_turnover=turnover)
            if not decision.accepted:
                result.skipped_entries.append({"symbol": symbol, "session": day, "reason": ",".join(decision.reasons)})
                continue
            charges = costs.buy(fill, decision.quantity)
            if fill * decision.quantity + charges.total > cash:
                result.skipped_entries.append({"symbol": symbol, "session": day, "reason": "insufficient_cash_after_charges"})
                continue
            cash -= fill * decision.quantity + charges.total
            positions[symbol] = _Position(symbol, signal_day, day, fill, decision.quantity, levels.stop, levels.target,
                                          charges.total)
            entered_today.add(symbol)
        pending = []

        # 2. Exits during the session.
        for symbol in sorted(list(positions)):
            pos = positions[symbol]
            bar = by_date.get(symbol, {}).get(day)
            if bar is None:
                continue  # no trading in this symbol today; carry the position
            pos.held += 1
            tick = ticks.get(symbol, D("0.05"))
            o, h, l = D(str(bar.open)), D(str(bar.high)), D(str(bar.low))
            if symbol not in entered_today and o <= pos.stop:
                close_position(pos, day, apply_slippage(o, slip, buy=False, tick=tick), "gap_stop")
            elif symbol not in entered_today and o >= pos.target:
                close_position(pos, day, apply_slippage(o, slip, buy=False, tick=tick), "gap_target")
            elif l <= pos.stop:
                close_position(pos, day, apply_slippage(pos.stop, slip, buy=False, tick=tick), "stop")
            elif h >= pos.target:
                close_position(pos, day, apply_slippage(pos.target, slip, buy=False, tick=tick), "target")
            elif pos.held >= config.horizon_sessions:
                close_position(pos, day, apply_slippage(bar.close, slip, buy=False, tick=tick), "expired")

        # 3. Close: mark to market and generate tomorrow's entries.
        for symbol, bars_on in by_date.items():
            if day in bars_on:
                last_close[symbol] = bars_on[day].close
        invested = sum((D(str(last_close.get(p.symbol, p.entry_price))) * p.quantity for p in positions.values()), D(0))
        result.equity_curve.append({"session_date": day, "equity": (cash + invested).quantize(D("0.01")),
                                    "cash": cash.quantize(D("0.01")), "invested": invested.quantize(D("0.01")),
                                    "positions": len(positions)})

        candidates = []
        for symbol in sorted(series):
            if symbol in positions or day not in index_of[symbol] or not can_enter(symbol, day):
                continue
            i = index_of[symbol][day]
            if i + 1 < window:
                continue
            visible = series[symbol][max(0, i + 1 - window - 10): i + 1]  # only bars closed by today
            evaluation = strategy.evaluate(visible, tick=ticks.get(symbol, D("0.05")))
            if evaluation.status == CANDIDATE and evaluation.levels is not None:
                candidates.append((symbol, evaluation.levels, day))
        candidates.sort(key=lambda c: (-c[1].reward_to_risk, c[0]))
        pending = candidates

    if sessions:
        last_day = sessions[-1].session_date
        for symbol in sorted(list(positions)):
            price = apply_slippage(last_close.get(symbol, float(positions[symbol].entry_price)), slip, buy=False,
                                   tick=ticks.get(symbol, D("0.05")))
            close_position(positions[symbol], last_day, price, "end_of_test")
        if result.equity_curve:
            result.equity_curve[-1] = {**result.equity_curve[-1], "equity": cash.quantize(D("0.01")),
                                       "cash": cash.quantize(D("0.01")), "invested": D("0.00"), "positions": 0}

    result.metrics = metrics.summarize(result.equity_curve, result.trades, float(policy.capital))
    result.manifest = {
        "engine": "trademind_quant.backtest", "quant_version": QUANT_VERSION,
        "strategy": {"name": strategy.name, "version": strategy.version, "params": strategy.params,
                     "config_hash": strategy.config_hash},
        "config": {k: str(v) for k, v in asdict(config).items()},
        "policy": {k: str(v) for k, v in asdict(policy).items()},
        "costs": costs.describe(),
        "calendar_version": calendar.version,
        "data_source": data_source,
        "data_fingerprint": data_fingerprint({s: series[s] for s in series}),
        "universe": sorted(series),
        "excluded": excluded,
        "sessions": len(sessions),
        "notes": "Price returns only (dividends excluded). Fills at open/stop/target/close with slippage; "
                 "a bar touching both stop and target is treated as a stop.",
    }
    return result


def manifest_hash(manifest: dict) -> str:
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, default=str).encode()).hexdigest()
