from decimal import Decimal

import pytest

from audit.models import AuditEvent
from signals import services
from signals.models import ImmutableError, RiskPolicyVersion, ScanRun, Signal, StrategyEvidenceSnapshot
from tenancy.models import Role

from .conftest import AS_OF, FAST_PULLBACK, LAST_SESSION, POLICY, add_candles, pullback_closes

pytestmark = pytest.mark.django_db


def set_policy(desk, **overrides):
    return desk(Role.OWNER).put("/api/v1/risk/policy", {**POLICY, **overrides}, format="json")


def create_strategy(desk, params=FAST_PULLBACK, name="trend_pullback"):
    return desk(Role.ANALYST).post("/api/v1/strategies", {"name": name, "params": params}, format="json")


def run_scan(desk, strategy_id, django_capture_on_commit_callbacks, key=None, as_of=AS_OF):
    headers = {"Idempotency-Key": key} if key else {}
    with django_capture_on_commit_callbacks(execute=True):
        response = desk(Role.ANALYST).post(f"/api/v1/strategies/{strategy_id}/runs",
                                           {"as_of": as_of.isoformat()}, format="json", headers=headers)
    return response


# ---- risk policy -------------------------------------------------------------


def test_policy_versions_and_roles(desk):
    assert desk(Role.VIEWER).get("/api/v1/risk/policy").status_code == 404
    first = set_policy(desk)
    assert first.status_code == 201 and first.json()["version"] == 1
    assert set_policy(desk, capital="750000").json()["version"] == 2
    current = desk(Role.VIEWER).get("/api/v1/risk/policy").json()
    assert current["version"] == 2 and current["capital"] == "750000.00"
    assert desk(Role.ANALYST).put("/api/v1/risk/policy", POLICY, format="json").status_code == 403
    assert AuditEvent.objects.filter(action="risk.policy_changed", tenant=desk.tenant).count() == 2


def test_policy_validation(desk):
    response = set_policy(desk, risk_per_trade_pct="12")
    assert response.status_code == 400
    assert "risk_per_trade_pct" in response.json()["error"]["details"]


def test_policy_versions_are_immutable(desk):
    set_policy(desk)
    policy = RiskPolicyVersion.objects.get()
    policy.capital = Decimal("1")
    with pytest.raises(ImmutableError):
        policy.save()


def test_kill_switch_creates_audited_version(desk):
    set_policy(desk)
    assert desk(Role.ANALYST).post("/api/v1/risk/kill-switch", {"engaged": True}, format="json").status_code == 403
    response = desk(Role.OWNER).post("/api/v1/risk/kill-switch", {"engaged": True, "reason": "volatile day"}, format="json")
    assert response.status_code == 201 and response.json()["kill_switch"] is True
    assert AuditEvent.objects.filter(action="risk.kill_switch_engaged", tenant=desk.tenant).exists()
    # Updating limits keeps the kill switch engaged.
    assert set_policy(desk, capital="600000").json()["kill_switch"] is True


# ---- strategies ----------------------------------------------------------------


def test_strategy_catalog_and_creation(desk):
    catalog = desk(Role.VIEWER).get("/api/v1/strategies/catalog").json()
    assert {s["name"] for s in catalog} == {"trend_pullback", "breakout"}

    first = create_strategy(desk)
    assert first.status_code == 201
    again = create_strategy(desk)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    assert desk(Role.VIEWER).post("/api/v1/strategies", {"name": "breakout"}, format="json").status_code == 403
    bad = create_strategy(desk, params={"nope": 1})
    assert bad.status_code == 400 and "params" in bad.json()["error"]["details"]


# ---- scan runs and signals -----------------------------------------------------------


def test_run_requires_risk_policy(desk, market, django_capture_on_commit_callbacks):
    strategy = create_strategy(desk).json()
    response = run_scan(desk, strategy["id"], django_capture_on_commit_callbacks)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "risk_policy_required"


def test_end_to_end_scan_creates_risk_checked_signal(desk, market, django_capture_on_commit_callbacks):
    set_policy(desk)
    strategy = create_strategy(desk).json()
    response = run_scan(desk, strategy["id"], django_capture_on_commit_callbacks)
    assert response.status_code == 202
    run = desk(Role.VIEWER).get(response.json()["status_url"]).json()
    assert run["status"] == "succeeded", run["error"]
    assert run["expected_session"] == LAST_SESSION.isoformat()
    assert run["counts"]["signals_accepted"] == 1 and run["counts"]["signals_rejected"] == 0

    signals = desk(Role.VIEWER).get("/api/v1/signals").json()["results"]
    assert [s["symbol"] for s in signals] == ["PULLA"]
    signal = signals[0]
    assert signal["status"] == "accepted" and signal["quantity"] > 0
    assert Decimal(signal["stop"]) < Decimal(signal["entry_reference"]) < Decimal(signal["target"])
    assert Decimal(signal["risk_amount"]) <= Decimal("5000")  # 1% of ₹5 lakh
    assert signal["risk_policy_version"] == 1

    detail = desk(Role.VIEWER).get(f"/api/v1/signals/{signal['id']}").json()
    assert {c["name"] for c in detail["evidence"]["conditions"]} >= {"rsi_in_pullback_zone"}
    assert all(c["passed"] for c in detail["risk_checks"])
    assert detail["analyses"] == []  # AI disabled by default
    assert AuditEvent.objects.filter(action="scan_run.completed", tenant=desk.tenant).exists()


def test_kill_switch_rejects_every_candidate(desk, market, django_capture_on_commit_callbacks):
    set_policy(desk)
    desk(Role.OWNER).post("/api/v1/risk/kill-switch", {"engaged": True}, format="json")
    strategy = create_strategy(desk).json()
    run_scan(desk, strategy["id"], django_capture_on_commit_callbacks)
    signal = Signal.objects.get()
    assert signal.status == "rejected" and signal.quantity == 0
    assert "kill_switch_off" in [c["name"] for c in signal.risk_checks if not c["passed"]]


def test_open_signal_blocks_duplicate_position(desk, market, django_capture_on_commit_callbacks):
    set_policy(desk)
    strategy = create_strategy(desk).json()
    run_scan(desk, strategy["id"], django_capture_on_commit_callbacks, key="first")
    run_scan(desk, strategy["id"], django_capture_on_commit_callbacks, key="second")
    first, second = Signal.objects.order_by("created_at")
    assert first.status == "accepted"
    assert second.status == "rejected"
    assert "not_already_held" in [c["name"] for c in second.risk_checks if not c["passed"]]


def test_idempotency_key_returns_original_run(desk, market, django_capture_on_commit_callbacks):
    set_policy(desk)
    strategy = create_strategy(desk).json()
    a = run_scan(desk, strategy["id"], django_capture_on_commit_callbacks, key="abc")
    b = run_scan(desk, strategy["id"], django_capture_on_commit_callbacks, key="abc")
    assert a.json()["id"] == b.json()["id"]
    assert ScanRun.objects.count() == 1 and Signal.objects.count() == 1


def test_changed_strategy_config_fails_the_run(desk, market, django_capture_on_commit_callbacks):
    set_policy(desk)
    strategy = create_strategy(desk).json()
    from signals.models import StrategyConfig

    StrategyConfig.objects.filter(pk=strategy["id"]).update(params={**FAST_PULLBACK, "rsi_low": 1.0})
    run = run_scan(desk, strategy["id"], django_capture_on_commit_callbacks).json()
    detail = desk(Role.VIEWER).get(f"/api/v1/runs/{run['id']}").json()
    assert detail["status"] == "failed" and "hash mismatch" in detail["error"]
    assert Signal.objects.count() == 0


def test_signals_are_immutable(desk, market, django_capture_on_commit_callbacks):
    set_policy(desk)
    run_scan(desk, create_strategy(desk).json()["id"], django_capture_on_commit_callbacks)
    signal = Signal.objects.get()
    signal.quantity = 1
    with pytest.raises(ImmutableError):
        signal.save()


# ---- tenant isolation --------------------------------------------------------------


def test_other_tenants_cannot_see_or_run(desk, market, django_capture_on_commit_callbacks, make_user, make_tenant, make_membership, api_client):
    set_policy(desk)
    strategy = create_strategy(desk).json()
    run = run_scan(desk, strategy["id"], django_capture_on_commit_callbacks).json()
    signal_id = str(Signal.objects.get().id)

    outsider = make_user("eve@desk-b.example")
    make_membership(outsider, make_tenant("Desk B"), Role.OWNER)
    api_client.force_authenticate(outsider)
    assert api_client.get("/api/v1/strategies").json() == []
    assert api_client.get(f"/api/v1/strategies/{strategy['id']}").status_code == 404
    assert api_client.post(f"/api/v1/strategies/{strategy['id']}/runs", {}, format="json").status_code == 404
    assert api_client.get(f"/api/v1/runs/{run['id']}").status_code == 404
    assert api_client.get("/api/v1/signals").json()["results"] == []
    assert api_client.get(f"/api/v1/signals/{signal_id}").status_code == 404
    assert api_client.get("/api/v1/risk/policy").status_code == 404


# ---- outcomes and evidence -------------------------------------------------------------


def test_outcomes_tracked_for_all_signals_and_evidence_computed(desk, market, django_capture_on_commit_callbacks):
    from datetime import date, datetime

    set_policy(desk)
    strategy = create_strategy(desk).json()
    run_scan(desk, strategy["id"], django_capture_on_commit_callbacks)
    signal = Signal.objects.get()

    assert services.evaluate_outcomes(as_of=AS_OF) == 1
    signal.refresh_from_db()
    assert signal.outcome.status == "pending" and signal.outcome.sessions_observed == 0

    # Next session (Fri 27 Nov) trades through the target.
    entry, target = float(signal.entry_reference), float(signal.target)
    closes = pullback_closes() + [target + 1]
    add_candles("PULLA", closes, end=date(2026, 11, 27),
                ohlc=[None] * (len(closes) - 1) + [(entry + 0.5, target + 2, entry - 0.5, target + 1)])
    services.evaluate_outcomes(as_of=datetime.fromisoformat("2026-11-27T16:30:00+05:30"))
    signal.refresh_from_db()
    assert signal.outcome.status == "target"
    assert signal.outcome.realized_r == signal.reward_risk.quantize(Decimal("0.0001"))

    snapshot = services.refresh_evidence(signal.strategy)
    assert snapshot.n == 1 and snapshot.wins == 1 and snapshot.status == "incubating"
    assert StrategyEvidenceSnapshot.objects.count() == 1
    evidence = desk(Role.VIEWER).get(f"/api/v1/strategies/{strategy['id']}/evidence").json()
    assert evidence["evidence"]["n"] == 1 and "not a performance claim" in evidence["note"]
    listed = desk(Role.VIEWER).get("/api/v1/strategies").json()[0]
    assert listed["latest_evidence"]["n"] == 1


def test_scheduled_task_runs():
    from signals.tasks import evaluate_outcomes

    assert evaluate_outcomes.apply().get() == {"outcomes_updated": 0, "evidence_snapshots": 0}
