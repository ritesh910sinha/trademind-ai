"""Paper order placement, session-by-session processing, consent and insights."""
from datetime import datetime
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from trademind_quant import risk as quant_risk
from trademind_quant.calendar import CalendarCoverageError, load_nse_calendar
from trademind_quant.costs import CostModel, apply_slippage
from trademind_quant.insights import all_insights
from trademind_quant.strategies.base import Levels

from audit.services import record_audit
from marketdata.models import Candle, Instrument
from signals.models import Signal
from signals.services import current_policy

from .models import ConsentRecord, JournalEntry, PaperAccount, PaperLedgerEntry, PaperOrder, PaperPosition, PaperTrade

D = Decimal
NOTICE_VERSION = "2026-11-27"
COSTS = CostModel()


class PaperError(Exception):
    def __init__(self, message: str, code: str = "paper_error"):
        super().__init__(message)
        self.code = code


# ---- consent -------------------------------------------------------------------


def has_consent(tenant, user, purpose: str) -> bool:
    latest = ConsentRecord.objects.for_tenant(tenant).filter(user=user, purpose=purpose).order_by("-created_at").first()
    return bool(latest and latest.granted)


@transaction.atomic
def set_consent(tenant, user, purpose: str, granted: bool, request=None) -> ConsentRecord:
    record = ConsentRecord.objects.create(tenant=tenant, user=user, purpose=purpose, granted=granted, notice_version=NOTICE_VERSION)
    erased = 0
    if not granted and purpose == ConsentRecord.Purpose.JOURNAL_ANALYTICS:
        # Withdrawal stops processing and erases the personal journal (DPDP Act s.6(6)).
        erased, _ = JournalEntry.objects.for_tenant(tenant).filter(user=user).delete()
    record_audit("consent.granted" if granted else "consent.withdrawn", request=request, tenant=tenant, actor=user,
                 subject=record, metadata={"purpose": purpose, "notice_version": NOTICE_VERSION, "journal_entries_erased": erased})
    return record


# ---- helpers ------------------------------------------------------------------


def _bar(account: PaperAccount, instrument: Instrument, session_date):
    return Candle.objects.filter(source=account.source, instrument=instrument, interval=Candle.Interval.DAY,
                                 start_at__date=session_date).first()


def last_close(account: PaperAccount, instrument: Instrument) -> Decimal | None:
    c = Candle.objects.filter(source=account.source, instrument=instrument, interval=Candle.Interval.DAY,
                              end_at__lte=timezone.now()).order_by("-start_at").first()
    return c.close if c else None


def _ledger(account, kind, amount: Decimal, order=None, memo=""):
    account.cash = (account.cash + amount).quantize(D("0.01"))
    account.save(update_fields=["cash"])
    PaperLedgerEntry.objects.create(tenant=account.tenant, account=account, kind=kind, amount=amount.quantize(D("0.01")),
                                    balance_after=account.cash, order=order, memo=memo[:255])


def realized_today(account: PaperAccount, session_date) -> Decimal:
    return sum((t.net_pnl for t in account.trades.filter(exit_session=session_date)), D(0))


def portfolio_state(account: PaperAccount, session_date=None) -> quant_risk.PortfolioState:
    positions = list(account.positions.select_related("instrument"))
    pending_buys = list(account.orders.filter(status=PaperOrder.Status.PENDING, side="buy").select_related("instrument"))
    held = frozenset(p.instrument.symbol for p in positions) | frozenset(o.instrument.symbol for o in pending_buys)
    if session_date is None:
        try:
            session_date = load_nse_calendar().latest_closed_session(timezone.now()).session_date
        except CalendarCoverageError:
            session_date = timezone.localdate()
    today = session_date
    return quant_risk.PortfolioState(len(held), held, account.cash, realized_today(account, today))


# ---- account and orders -----------------------------------------------------------


@transaction.atomic
def open_account(tenant, *, starting_cash: Decimal, source, user=None) -> PaperAccount:
    if PaperAccount.objects.filter(tenant=tenant).exists():
        raise PaperError("This workspace already has a paper account.", "paper_account_exists")
    account = PaperAccount.objects.create(tenant=tenant, source=source, starting_cash=starting_cash, cash=D(0))
    _ledger(account, PaperLedgerEntry.Kind.DEPOSIT, starting_cash, memo="Starting virtual cash")
    record_audit("paper.account_opened", tenant=tenant, actor=user, subject=account, metadata={"starting_cash": str(starting_cash)})
    return account


def _evaluate_buy(account: PaperAccount, *, signal: Signal | None = None, symbol: str | None = None,
                  quantity: int | None = None, stop=None, target=None):
    """Run a buy through the risk gate without saving anything. Returns (instrument, levels, decision, quantity)."""
    tenant = account.tenant
    # Buy: from an accepted signal, or manual with explicit stop and target.
    if signal is not None:
        if signal.tenant_id != tenant.id:
            raise PaperError("Signal not found.", "not_found")
        if signal.status != Signal.Status.ACCEPTED:
            raise PaperError("Only signals accepted by the risk gate can be paper traded.", "signal_not_accepted")
        instrument, levels, setup_qty = signal.instrument, signal.levels(), signal.quantity
    else:
        instrument = Instrument.objects.filter(symbol=(symbol or "").upper()).first()
        if instrument is None:
            raise PaperError("Unknown symbol.", "unknown_symbol")
        ref = last_close(account, instrument)
        if ref is None or stop in (None, "") or target in (None, ""):
            raise PaperError("Manual buys need a symbol with price data, a stop and a target.", "levels_required")
        levels, setup_qty = Levels(ref, D(str(stop)), D(str(target))), None
    if quantity is not None and quantity < 1:
        raise PaperError("Quantity must be at least 1.", "invalid_quantity")

    policy_row = current_policy(tenant)
    if policy_row is None:
        raise PaperError("Set a risk policy first.", "risk_policy_required")
    policy = policy_row.to_policy()
    bars = list(Candle.objects.filter(source=account.source, instrument=instrument, interval=Candle.Interval.DAY)
                .order_by("-start_at")[:20])
    turnover = quant_risk.average_turnover([float(b.close) for b in bars], [b.volume for b in bars])
    decision = quant_risk.evaluate(instrument.symbol, levels, policy, portfolio_state(account), avg_turnover=turnover)
    qty = min(q for q in (quantity, decision.quantity) if q) if decision.accepted else (quantity or setup_qty or 1)
    return instrument, levels, decision, max(qty, 1)


def preview_buy(account: PaperAccount, **kwargs) -> dict:
    """What a buy would do: the size the risk gate allows, every check, and the Indian charges, at the reference price."""
    instrument, levels, decision, qty = _evaluate_buy(account, **kwargs)
    ref = levels.entry_reference
    buy = COSTS.buy(ref, qty)
    sell_target = COSTS.sell(levels.target, qty)
    sell_stop = COSTS.sell(levels.stop, qty)
    risk_per_share = levels.entry_reference - levels.stop
    reward_per_share = levels.target - levels.entry_reference
    q = lambda v: v.quantize(D("0.01"))  # noqa: E731
    return {
        "symbol": instrument.symbol, "accepted": decision.accepted, "reasons": list(decision.reasons),
        "checks": [c.__dict__ for c in decision.checks], "quantity": qty,
        "entry_reference": ref, "stop": levels.stop, "target": levels.target,
        "position_value": q(ref * qty), "cash": account.cash,
        "risk_per_share": risk_per_share, "reward_risk": (reward_per_share / risk_per_share).quantize(D("0.01")) if risk_per_share > 0 else None,
        "buy_charges": buy.total, "round_trip_charges_at_target": q(buy.total + sell_target.total),
        "net_profit_at_target": q(reward_per_share * qty - buy.total - sell_target.total),
        "net_loss_at_stop": q(-risk_per_share * qty - buy.total - sell_stop.total),
        "fills_at": "next session open",
    }


@transaction.atomic
def place_order(account: PaperAccount, user, *, side: str, signal: Signal | None = None, symbol: str | None = None,
                quantity: int | None = None, stop=None, target=None, idempotency_key=None, request=None) -> tuple[PaperOrder, bool]:
    tenant = account.tenant
    if idempotency_key:
        existing = PaperOrder.objects.for_tenant(tenant).filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing, False

    if side == "sell":
        instrument = Instrument.objects.filter(symbol=(symbol or "").upper()).first()
        position = account.positions.filter(instrument=instrument).first() if instrument else None
        if position is None:
            raise PaperError("You have no open paper position in that symbol.", "no_position")
        qty = quantity or position.quantity
        if qty > position.quantity:
            raise PaperError("Cannot sell more than you hold.", "quantity_exceeds_position")
        order = PaperOrder.objects.create(tenant=tenant, account=account, instrument=instrument, side="sell", quantity=qty,
                                          reason="manual", idempotency_key=idempotency_key, placed_by=user)
        record_audit("paper.order_placed", request=request, tenant=tenant, actor=user, subject=order, metadata={"side": "sell"})
        return order, True

    instrument, levels, decision, qty = _evaluate_buy(account, signal=signal, symbol=symbol, quantity=quantity,
                                                     stop=stop, target=target)
    order = PaperOrder.objects.create(
        tenant=tenant, account=account, signal=signal, instrument=instrument, side="buy", quantity=max(qty, 1),
        stop=levels.stop, target=levels.target, risk_checks=[c.__dict__ for c in decision.checks],
        status=PaperOrder.Status.PENDING if decision.accepted else PaperOrder.Status.REJECTED,
        reason="" if decision.accepted else "risk: " + ", ".join(decision.reasons),
        idempotency_key=idempotency_key, placed_by=user,
    )
    record_audit("paper.order_placed", request=request, tenant=tenant, actor=user, subject=order,
                 metadata={"side": "buy", "status": order.status, "signal": str(signal.id) if signal else None})
    return order, True


def cancel_order(order: PaperOrder, user, request=None) -> PaperOrder:
    if order.status != PaperOrder.Status.PENDING:
        raise PaperError("Only pending orders can be cancelled.", "not_pending")
    order.status, order.reason = PaperOrder.Status.CANCELLED, "cancelled by user"
    order.save(update_fields=["status", "reason"])
    record_audit("paper.order_cancelled", request=request, tenant=order.tenant, actor=user, subject=order)
    return order


# ---- processing -----------------------------------------------------------------------


def _close(account, position: PaperPosition, session_date, price: Decimal, reason: str, order=None):
    charges = COSTS.sell(price, position.quantity)
    if order is None:
        order = PaperOrder.objects.create(tenant=account.tenant, account=account, instrument=position.instrument, side="sell",
                                          quantity=position.quantity, status=PaperOrder.Status.FILLED, reason=reason)
    order.status, order.fill_session, order.fill_price, order.charges = PaperOrder.Status.FILLED, session_date, price, charges.total
    order.save(update_fields=["status", "fill_session", "fill_price", "charges"])
    _ledger(account, PaperLedgerEntry.Kind.SELL, price * position.quantity, order, f"Sell {position.quantity} {position.instrument.symbol}")
    _ledger(account, PaperLedgerEntry.Kind.CHARGES, -charges.total, order, "Charges on sell")
    gross = (price - position.avg_price) * position.quantity
    total_charges = position.entry_charges + charges.total
    risk = (position.avg_price - position.stop) if position.stop else None
    entry_order = position.entry_order
    PaperTrade.objects.create(
        tenant=account.tenant, account=account, instrument=position.instrument, signal=position.signal,
        placed_by=entry_order.placed_by, setup=position.signal.strategy.name if position.signal else "manual",
        entry_session=position.opened_session, exit_session=session_date, entry_price=position.avg_price, exit_price=price,
        quantity=position.quantity, planned_quantity=position.signal.quantity if position.signal else None,
        stop=position.stop, target=position.target, exit_reason=reason, holding_sessions=position.sessions_held,
        gross_pnl=gross.quantize(D("0.01")), charges=total_charges, net_pnl=(gross - total_charges).quantize(D("0.01")),
        r_multiple=((price - position.avg_price) / risk).quantize(D("0.0001")) if risk and risk > 0 else None,
    )
    position.delete()


def _process_session(account: PaperAccount, session) -> dict:
    stats = {"filled": 0, "rejected": 0, "exits": 0}
    slip = account.slippage_bps
    pending = account.orders.filter(status=PaperOrder.Status.PENDING, placed_at__lt=session.open_at).select_related("instrument", "signal")
    entered = set()
    for order in pending.order_by("placed_at"):
        bar = _bar(account, order.instrument, session.session_date)
        if bar is None:
            continue  # no trading in this symbol yet; stays pending
        tick = order.instrument.tick_size
        if order.side == "sell":
            position = account.positions.filter(instrument=order.instrument).first()
            if position is None:
                order.status, order.reason = PaperOrder.Status.REJECTED, "position already closed"
                order.save(update_fields=["status", "reason"])
                continue
            _close(account, position, session.session_date, apply_slippage(bar.open, slip, buy=False, tick=tick), "manual", order)
            stats["exits"] += 1
            continue
        reject = None
        if order.stop is not None and bar.open <= order.stop:
            reject = "gap below stop at open"
        elif order.target is not None and bar.open >= order.target:
            reject = "gap above target at open"
        policy_row = current_policy(account.tenant)
        if not reject and policy_row is not None:
            limit = policy_row.capital * policy_row.max_daily_loss_pct / 100
            if realized_today(account, session.session_date) <= -limit:
                reject = "daily loss limit reached"
            elif policy_row.kill_switch:
                reject = "kill switch engaged"
        fill = apply_slippage(bar.open, slip, buy=True, tick=tick)
        charges = COSTS.buy(fill, order.quantity)
        if not reject and fill * order.quantity + charges.total > account.cash:
            reject = "insufficient paper cash"
        if reject:
            order.status, order.reason = PaperOrder.Status.REJECTED, reject
            order.save(update_fields=["status", "reason"])
            stats["rejected"] += 1
            continue
        order.status, order.fill_session, order.fill_price, order.charges = PaperOrder.Status.FILLED, session.session_date, fill, charges.total
        order.save(update_fields=["status", "fill_session", "fill_price", "charges"])
        _ledger(account, PaperLedgerEntry.Kind.BUY, -(fill * order.quantity), order, f"Buy {order.quantity} {order.instrument.symbol}")
        _ledger(account, PaperLedgerEntry.Kind.CHARGES, -charges.total, order, "Charges on buy")
        PaperPosition.objects.create(tenant=account.tenant, account=account, instrument=order.instrument, signal=order.signal,
                                     entry_order=order, quantity=order.quantity, avg_price=fill, stop=order.stop,
                                     target=order.target, entry_charges=charges.total, opened_session=session.session_date)
        entered.add(order.instrument_id)
        stats["filled"] += 1

    for position in list(account.positions.select_related("instrument", "signal__strategy", "entry_order__placed_by")):
        bar = _bar(account, position.instrument, session.session_date)
        if bar is None:
            continue
        position.sessions_held += 1
        position.save(update_fields=["sessions_held"])
        tick = position.instrument.tick_size
        new = position.instrument_id in entered
        exit_price, reason = None, None
        if position.stop is not None and not new and bar.open <= position.stop:
            exit_price, reason = bar.open, "gap_stop"
        elif position.target is not None and not new and bar.open >= position.target:
            exit_price, reason = bar.open, "gap_target"
        elif position.stop is not None and bar.low <= position.stop:
            exit_price, reason = position.stop, "stop"
        elif position.target is not None and bar.high >= position.target:
            exit_price, reason = position.target, "target"
        elif position.sessions_held >= account.horizon_sessions:
            exit_price, reason = bar.close, "expired"
        if reason:
            _close(account, position, session.session_date, apply_slippage(exit_price, slip, buy=False, tick=tick), reason)
            stats["exits"] += 1
    return stats


def process_account(account: PaperAccount, as_of: datetime | None = None) -> dict:
    """Process every closed session since the last run, in order. Idempotent."""
    as_of = as_of or timezone.now()
    account = PaperAccount.objects.get(pk=account.pk)  # never trust a caller's possibly stale copy
    calendar = load_nse_calendar()
    try:
        latest = calendar.latest_closed_session(as_of)
    except CalendarCoverageError as exc:
        return {"sessions": 0, "filled": 0, "rejected": 0, "exits": 0, "error": str(exc)}
    start = account.last_processed_session or account.created_at.astimezone(timezone.get_current_timezone()).date()
    sessions = [s for s in calendar.sessions(start, latest.session_date)
                if account.last_processed_session is None or s.session_date > account.last_processed_session]
    totals = {"sessions": 0, "filled": 0, "rejected": 0, "exits": 0}
    for session in sessions:
        with transaction.atomic():
            account = PaperAccount.objects.select_for_update().get(pk=account.pk)
            stats = _process_session(account, session)
            account.last_processed_session = session.session_date
            account.save(update_fields=["last_processed_session"])
        totals["sessions"] += 1
        for k in ("filled", "rejected", "exits"):
            totals[k] += stats[k]
    return totals


def process_all(as_of: datetime | None = None) -> int:
    count = 0
    for account in PaperAccount.objects.all():
        process_account(account, as_of)
        count += 1
    return count


# ---- portfolio and insights ---------------------------------------------------------------


def portfolio(account: PaperAccount) -> dict:
    positions, invested = [], D(0)
    for p in account.positions.select_related("instrument"):
        price = last_close(account, p.instrument) or p.avg_price
        value = price * p.quantity
        invested += value
        positions.append({"symbol": p.instrument.symbol, "quantity": p.quantity, "avg_price": p.avg_price, "last_close": price,
                          "market_value": value.quantize(D("0.01")), "unrealized_pnl": ((price - p.avg_price) * p.quantity).quantize(D("0.01")),
                          "stop": p.stop, "target": p.target, "opened_session": p.opened_session, "sessions_held": p.sessions_held})
    realized = sum((t.net_pnl for t in account.trades.all()), D(0))
    equity = account.cash + invested
    return {"starting_cash": account.starting_cash, "cash": account.cash, "invested": invested.quantize(D("0.01")),
            "equity": equity.quantize(D("0.01")), "total_return_pct": ((equity / account.starting_cash - 1) * 100).quantize(D("0.01")),
            "realized_pnl": realized, "positions": positions,
            "pending_orders": account.orders.filter(status=PaperOrder.Status.PENDING).count(),
            "last_processed_session": account.last_processed_session}


def user_insights(tenant, user) -> dict:
    trades = []
    account = PaperAccount.objects.filter(tenant=tenant).first()
    if account:
        for t in account.trades.filter(placed_by=user):
            trades.append({"entry_date": t.entry_session, "exit_date": t.exit_session, "holding_sessions": t.holding_sessions,
                           "net_pnl": t.net_pnl, "gross_pnl": t.gross_pnl, "charges": t.charges, "r_multiple": t.r_multiple or 0,
                           "quantity": t.quantity, "planned_quantity": t.planned_quantity, "stop": t.stop,
                           "exit_price": t.exit_price, "exit_reason": t.exit_reason, "setup": t.setup})
    for j in JournalEntry.objects.for_tenant(tenant).filter(user=user, paper_trade__isnull=True, exit_price__isnull=False,
                                                            entry_price__isnull=False, quantity__isnull=False):
        gross = (j.exit_price - j.entry_price) * j.quantity
        risk = (j.entry_price - j.stop) if j.stop else None
        hold = (j.exit_date - j.entry_date).days if j.exit_date and j.entry_date else 0
        trades.append({"entry_date": j.entry_date or j.created_at.date(), "exit_date": j.exit_date, "holding_sessions": hold,
                       "net_pnl": gross - j.charges, "gross_pnl": gross, "charges": j.charges,
                       "r_multiple": (j.exit_price - j.entry_price) / risk if risk and risk > 0 else 0, "quantity": j.quantity,
                       "planned_quantity": j.planned_quantity, "stop": j.stop, "exit_price": j.exit_price,
                       "exit_reason": "manual", "setup": j.setup or "manual"})
    return all_insights(trades)
