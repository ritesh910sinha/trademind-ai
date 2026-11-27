from datetime import date, datetime
from decimal import Decimal as D

import pytest

from audit.models import AuditEvent
from paper import services
from paper.models import AppendOnly, JournalEntry, PaperAccount, PaperLedgerEntry, PaperOrder, PaperTrade
from signals.models import Signal
from signals.tests.conftest import AS_OF, FAST_PULLBACK, POLICY, add_candles, pullback_closes
from tenancy.models import Role

pytestmark = pytest.mark.django_db

FRI_CLOSE = datetime.fromisoformat("2026-11-27T16:30:00+05:30")
MON_CLOSE = datetime.fromisoformat("2026-11-30T16:30:00+05:30")


@pytest.fixture
def signal(desk, market, django_capture_on_commit_callbacks):
    desk(Role.OWNER).put("/api/v1/risk/policy", POLICY, format="json")
    strategy = desk(Role.ANALYST).post("/api/v1/strategies", {"name": "trend_pullback", "params": FAST_PULLBACK}, format="json").json()
    with django_capture_on_commit_callbacks(execute=True):
        desk(Role.ANALYST).post(f"/api/v1/strategies/{strategy['id']}/runs", {"as_of": AS_OF.isoformat()}, format="json")
    return Signal.objects.get(status="accepted")  # PULLA: ref 133.30, stop 124.55, target 150.80


@pytest.fixture
def account(desk, signal):
    response = desk(Role.OWNER).post("/api/v1/paper/account", {"starting_cash": "500000"}, format="json")
    assert response.status_code == 201
    PaperAccount.objects.update(created_at=AS_OF)  # make processing start from the signal's session
    return PaperAccount.objects.get()


def place(desk, key="k1", **body):
    response = desk(Role.ANALYST).post("/api/v1/paper/orders", body, format="json", headers={"Idempotency-Key": key})
    if response.status_code in (200, 201):
        PaperOrder.objects.filter(pk=response.json()["id"]).update(placed_at=AS_OF)
    return response


def session(closes_extra, end, ohlc_extra):
    closes = pullback_closes() + closes_extra
    add_candles("PULLA", closes, end=end, ohlc=[None] * len(pullback_closes()) + ohlc_extra)


def test_account_lifecycle_and_roles(desk, signal):
    assert desk(Role.VIEWER).get("/api/v1/paper/account").status_code == 404
    assert desk(Role.ANALYST).post("/api/v1/paper/account", {"starting_cash": "500000"}, format="json").status_code == 403
    assert desk(Role.OWNER).post("/api/v1/paper/account", {"starting_cash": "100"}, format="json").status_code == 400
    assert desk(Role.OWNER).post("/api/v1/paper/account", {"starting_cash": "500000"}, format="json").status_code == 201
    again = desk(Role.OWNER).post("/api/v1/paper/account", {"starting_cash": "500000"}, format="json")
    assert again.status_code == 409 and again.json()["error"]["code"] == "paper_account_exists"
    portfolio = desk(Role.VIEWER).get("/api/v1/paper/account").json()
    assert portfolio["cash"] == "500000.00" and portfolio["positions"] == []


def test_signal_to_filled_trade_with_costs(desk, account, signal):
    order = place(desk, signal=str(signal.id)).json()
    assert order["status"] == "pending" and order["quantity"] == signal.quantity
    assert all(c["passed"] for c in order["risk_checks"])

    # Friday: opens inside the levels and trades through the target the same day.
    session([135.0], date(2026, 11, 27), [(134.0, 152.0, 133.0, 151.0)])
    result = services.process_account(account, as_of=FRI_CLOSE)
    assert result["filled"] == 1 and result["exits"] == 1

    filled = PaperOrder.objects.get(pk=order["id"])
    assert filled.status == "filled" and filled.fill_price == D("134.15")  # 134.00 + 10 bps, rounded up to tick
    trade = PaperTrade.objects.get()
    assert trade.exit_reason == "target" and trade.exit_price == D("150.60")  # 150.80 - 10 bps, rounded down
    assert trade.net_pnl == trade.gross_pnl - trade.charges and trade.charges > 0
    account.refresh_from_db()
    assert account.cash == D("500000.00") + trade.net_pnl
    kinds = list(PaperLedgerEntry.objects.values_list("kind", flat=True))
    assert kinds == ["deposit", "buy", "charges", "sell", "charges"]
    assert services.process_account(account, as_of=FRI_CLOSE)["sessions"] == 0  # idempotent


def test_idempotency_and_key_required(desk, account, signal):
    a = place(desk, key="same", signal=str(signal.id))
    b = place(desk, key="same", signal=str(signal.id))
    assert a.status_code == 201 and b.status_code == 200 and a.json()["id"] == b.json()["id"]
    missing = desk(Role.ANALYST).post("/api/v1/paper/orders", {"signal": str(signal.id)}, format="json")
    assert missing.status_code == 400


def test_kill_switch_and_duplicate_rejected_at_placement(desk, account, signal):
    place(desk, key="one", signal=str(signal.id))
    duplicate = place(desk, key="two", signal=str(signal.id)).json()
    assert duplicate["status"] == "rejected" and "not_already_held" in duplicate["reason"]
    PaperOrder.objects.all().update(status="cancelled")
    desk(Role.OWNER).post("/api/v1/risk/kill-switch", {"engaged": True}, format="json")
    blocked = place(desk, key="three", signal=str(signal.id)).json()
    assert blocked["status"] == "rejected" and "kill_switch_off" in blocked["reason"]


def test_daily_loss_limit_blocks_fills(desk, account, signal):
    order = place(desk, signal=str(signal.id)).json()
    PaperTrade.objects.create(  # an earlier loss today beyond 2% of ₹5 lakh
        tenant=account.tenant, account=account, instrument=signal.instrument, entry_session=date(2026, 11, 20),
        exit_session=date(2026, 11, 27), entry_price=D("100"), exit_price=D("90"), quantity=1100, exit_reason="stop",
        holding_sessions=3, gross_pnl=D("-11000"), charges=D("0"), net_pnl=D("-11000"),
    )
    session([135.0], date(2026, 11, 27), [(134.0, 136.0, 133.0, 135.0)])
    services.process_account(account, as_of=FRI_CLOSE)
    o = PaperOrder.objects.get(pk=order["id"])
    assert o.status == "rejected" and o.reason == "daily loss limit reached"


def test_gap_rejects_and_manual_sell(desk, account, signal):
    order = place(desk, signal=str(signal.id)).json()
    session([135.0], date(2026, 11, 27), [(134.0, 136.0, 133.0, 135.0)])  # fills, no exit
    services.process_account(account, as_of=FRI_CLOSE)
    assert PaperOrder.objects.get(pk=order["id"]).status == "filled"
    portfolio = desk(Role.VIEWER).get("/api/v1/paper/account").json()
    assert portfolio["positions"][0]["symbol"] == "PULLA"

    sell = place(desk, key="sell", side="sell", symbol="PULLA").json()
    assert sell["status"] == "pending"
    session([135.0, 137.0], date(2026, 11, 30), [(134.0, 136.0, 133.0, 135.0), (136.0, 138.0, 135.5, 137.0)])
    services.process_account(account, as_of=MON_CLOSE)
    trade = PaperTrade.objects.get()
    assert trade.exit_reason == "manual" and trade.exit_price == D("135.85")  # 136.00 - 10 bps
    assert place(desk, key="sell2", side="sell", symbol="PULLA").status_code == 400  # nothing left to sell


def test_cancel_and_ledger_is_append_only(desk, account, signal):
    order = place(desk, signal=str(signal.id)).json()
    assert desk(Role.ANALYST).post(f"/api/v1/paper/orders/{order['id']}/cancel").json()["status"] == "cancelled"
    assert desk(Role.ANALYST).post(f"/api/v1/paper/orders/{order['id']}/cancel").status_code == 400
    entry = PaperLedgerEntry.objects.first()
    entry.amount = D("1")
    with pytest.raises(AppendOnly):
        entry.save()
    with pytest.raises(AppendOnly):
        entry.delete()


def test_consent_journal_insights_and_erasure(desk, account):
    client = desk(Role.ANALYST)
    consents = client.get("/api/v1/consents").json()
    assert all(not p["granted"] for p in consents["purposes"])
    assert client.get("/api/v1/journal").json()["error"]["code"] == "consent_required"
    assert client.get("/api/v1/insights").status_code == 403

    client.post("/api/v1/consents", {"purpose": "journal_analytics", "granted": True}, format="json")
    created = client.post("/api/v1/journal", {"symbol": "INFY", "setup": "breakout", "entry_date": "2026-10-01",
                                              "exit_date": "2026-10-08", "entry_price": "1500", "exit_price": "1560",
                                              "quantity": 10, "stop": "1450", "notes": "Followed the plan.",
                                              "tags": ["patient"]}, format="json")
    assert created.status_code == 201
    insights = client.get("/api/v1/insights").json()
    assert insights["closed_trades"] == 1
    assert all(i["status"] == "insufficient_data" for i in insights["insights"])

    client.post("/api/v1/consents", {"purpose": "journal_analytics", "granted": False}, format="json")
    assert JournalEntry.objects.count() == 0  # erased on withdrawal
    assert AuditEvent.objects.filter(action="consent.withdrawn").exists()
    assert client.get("/api/v1/journal").status_code == 403


def test_isolation_and_admin_only_processing(desk, account, signal, make_user, make_tenant, make_membership, api_client):
    place(desk, signal=str(signal.id))
    assert desk(Role.ANALYST).post("/api/v1/paper/process").status_code == 403
    assert desk(Role.OWNER).post("/api/v1/paper/process").status_code == 200
    eve = make_user("eve@desk-b.example")
    make_membership(eve, make_tenant("Desk B"), Role.OWNER)
    api_client.force_authenticate(eve)
    assert api_client.get("/api/v1/paper/account").status_code == 404
    assert api_client.get("/api/v1/paper/orders").status_code == 404
    order_id = PaperOrder.objects.first().id
    assert api_client.post(f"/api/v1/paper/orders/{order_id}/cancel").status_code == 404


def test_process_task_runs():
    from paper.tasks import process_all

    assert process_all.apply().get() == 0


def test_order_preview_is_a_dry_run(desk, account, signal):
    from_signal = desk(Role.VIEWER).post("/api/v1/paper/orders/preview", {"signal": str(signal.id)}, format="json")
    assert from_signal.status_code == 200, from_signal.content
    p = from_signal.json()
    assert p["accepted"] is True and p["quantity"] == signal.quantity and p["symbol"] == "PULLA"
    assert D(p["buy_charges"]) > 0 and D(p["round_trip_charges_at_target"]) > D(p["buy_charges"])
    gross_target = (D(p["target"]) - D(p["entry_reference"])) * p["quantity"]
    assert D(p["net_profit_at_target"]) == gross_target - D(p["round_trip_charges_at_target"])
    assert D(p["net_loss_at_stop"]) < 0

    manual = desk(Role.VIEWER).post("/api/v1/paper/orders/preview",
                                    {"symbol": "pulla", "stop": "125", "target": "150", "quantity": "10"}, format="json").json()
    assert manual["accepted"] is True and manual["quantity"] == 10 and manual["reward_risk"] is not None
    poor = desk(Role.VIEWER).post("/api/v1/paper/orders/preview",
                                  {"symbol": "PULLA", "stop": "125", "target": "135"}, format="json").json()
    assert poor["accepted"] is False and poor["reasons"]
    missing = desk(Role.VIEWER).post("/api/v1/paper/orders/preview", {"symbol": "PULLA"}, format="json")
    assert missing.status_code == 400 and "levels_required" in missing.json()["error"]["details"]
    zero = desk(Role.VIEWER).post("/api/v1/paper/orders/preview",
                                  {"symbol": "PULLA", "stop": "125", "target": "150", "quantity": "-3"}, format="json")
    assert zero.status_code == 400
    assert PaperOrder.objects.count() == 0  # nothing was placed
