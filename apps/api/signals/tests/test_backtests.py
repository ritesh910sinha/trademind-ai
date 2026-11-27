from datetime import date, timedelta
from io import StringIO

import pytest
from django.core.management import call_command

from marketdata.models import Candle, CorporateAction, Instrument
from marketdata.quant import historical_universe, load_history
from signals.models import BacktestRun
from tenancy.models import Role

from .conftest import POLICY

pytestmark = pytest.mark.django_db

PERMISSIVE = {"adx_min": 10.0, "volume_mult": 1.0, "lookback": 10}


@pytest.fixture
def history(db):
    call_command("load_fixture_data", days=700, end=date(2026, 11, 26), stdout=StringIO())


def setup(desk, params=PERMISSIVE):
    desk(Role.OWNER).put("/api/v1/risk/policy", POLICY, format="json")
    return desk(Role.ANALYST).post("/api/v1/strategies", {"name": "breakout", "params": params}, format="json").json()


def start_backtest(desk, strategy_id, capture, kind="backtests", **body):
    payload = {"start": "2026-01-01", "end": "2026-11-26", **body}
    with capture(execute=True):
        return desk(Role.ANALYST).post(f"/api/v1/strategies/{strategy_id}/{kind}", payload, format="json")


def test_backtest_end_to_end(desk, history, django_capture_on_commit_callbacks):
    strategy = setup(desk)
    response = start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks)
    assert response.status_code == 202
    run = desk(Role.VIEWER).get(response.json()["status_url"]).json()
    assert run["status"] == "succeeded", run["error"]
    m = run["metrics"]
    assert {"total_return", "sharpe", "max_drawdown", "avg_exposure", "trades", "win_rate", "total_charges_inr"} <= set(m)
    assert m["trades"] == len(run["trades"]) and m["trades"] > 0
    assert run["manifest"]["costs"]["version"] == "groww-nse-delivery-2026-03"
    assert set(run["manifest"]["universe"]) == {"DEMOALPHA", "DEMOBETA", "DEMOGAMMA"}
    assert len(run["manifest"]["manifest_hash"]) == 64
    trade = run["trades"][0]
    assert {"entry_price", "exit_price", "charges", "net_pnl", "exit_reason", "r_multiple"} <= set(trade)
    assert run["equity_curve"][0]["session_date"] >= "2026-01-01"


def test_backtests_are_reproducible(desk, history, django_capture_on_commit_callbacks):
    strategy = setup(desk)
    a = start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks).json()
    b = start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks).json()
    ra, rb = (BacktestRun.objects.get(pk=x["id"]) for x in (a, b))
    assert ra.metrics == rb.metrics and ra.trades == rb.trades
    assert ra.manifest["manifest_hash"] == rb.manifest["manifest_hash"]


def test_walk_forward(desk, history, django_capture_on_commit_callbacks):
    strategy = setup(desk)
    response = start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks, kind="walk-forward",
                              param_grid={"lookback": [10, 20]}, train_sessions=80, test_sessions=40)
    run = desk(Role.VIEWER).get(response.json()["status_url"]).json()
    assert run["status"] == "succeeded", run["error"]
    assert run["summary"]["folds"] == len(run["folds"]) >= 2
    assert {"oos_sharpe", "psr", "dsr", "pbo"} <= set(run["summary"])
    for fold in run["folds"]:
        assert fold["train"][1] < fold["test"][0]


@pytest.mark.parametrize(
    "body, message",
    [
        ({"param_grid": {"nope": [1]}}, "unknown parameters"),
        ({"param_grid": {"lookback": list(range(10, 24))}}, "limit is 12"),
        ({"param_grid": {"lookback": ["ten"]}}, "list of numbers"),
    ],
)
def test_walk_forward_validation(desk, history, django_capture_on_commit_callbacks, body, message):
    strategy = setup(desk)
    response = start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks, kind="walk-forward", **body)
    assert response.status_code == 400
    assert message in str(response.json()["error"]["details"])


def test_backtest_request_validation(desk, history, django_capture_on_commit_callbacks):
    strategy = setup(desk)
    future = start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks, end="2030-01-01")
    assert future.status_code == 400
    backwards = start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks, start="2026-06-01", end="2026-01-01")
    assert backwards.status_code == 400


def test_backtest_requires_policy_and_role(desk, history, django_capture_on_commit_callbacks):
    strategy = desk(Role.ANALYST).post("/api/v1/strategies", {"name": "breakout"}, format="json").json()
    assert start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks).status_code == 409
    with django_capture_on_commit_callbacks(execute=True):
        viewer = desk(Role.VIEWER).post(f"/api/v1/strategies/{strategy['id']}/backtests",
                                        {"start": "2026-01-01", "end": "2026-02-01"}, format="json")
    assert viewer.status_code == 403


def test_backtest_isolation(desk, history, django_capture_on_commit_callbacks, make_user, make_tenant, make_membership, api_client):
    strategy = setup(desk)
    run = start_backtest(desk, strategy["id"], django_capture_on_commit_callbacks).json()
    eve = make_user("eve@desk-b.example")
    make_membership(eve, make_tenant("Desk B"), Role.OWNER)
    api_client.force_authenticate(eve)
    assert api_client.get(f"/api/v1/backtests/{run['id']}").status_code == 404
    assert api_client.get("/api/v1/backtests").json() == []
    assert api_client.post(f"/api/v1/strategies/{strategy['id']}/backtests",
                           {"start": "2026-01-01", "end": "2026-02-01"}, format="json").status_code == 404


def test_corporate_actions_adjust_history(history):
    alpha = Instrument.objects.get(symbol="DEMOALPHA")
    ex = date(2026, 6, 1)
    CorporateAction.objects.create(instrument=alpha, kind="split", ex_date=ex, old_shares=1, new_shares=2, source="test")
    from marketdata.models import MarketDataSource

    source = MarketDataSource.objects.get(code="fixture")
    raw = Candle.objects.filter(instrument=alpha, start_at__date__lt=ex).order_by("-start_at").first()
    bars = load_history(source, [alpha], start=ex - timedelta(days=10), end=ex + timedelta(days=10))["DEMOALPHA"]
    before = [b for b in bars if b.session_date < ex][-1]
    after = [b for b in bars if b.session_date >= ex][0]
    raw_after = Candle.objects.get(instrument=alpha, start_at=after.start_at)
    assert before.close == pytest.approx(float(raw.close) / 2)
    assert after.close == pytest.approx(float(raw_after.close))


def test_historical_universe_respects_listing_dates(history):
    Instrument.objects.filter(symbol="DEMOBETA").update(active_to=date(2025, 6, 30))
    Instrument.objects.filter(symbol="DEMOGAMMA").update(active_from=date(2026, 12, 1))
    symbols = [i.symbol for i in historical_universe(date(2026, 1, 1), date(2026, 11, 26))]
    assert symbols == ["DEMOALPHA"]
    assert "DEMOBETA" in [i.symbol for i in historical_universe(date(2025, 1, 1), date(2025, 12, 31))]


def test_run_backtest_command(history):
    out = StringIO()
    call_command("run_backtest", "--strategy", "breakout", "--start", "2026-03-02", "--end", "2026-11-26",
                 "--param", "adx_min=10", "--param", "volume_mult=1.0", stdout=out)
    text = out.getvalue()
    assert "SYNTHETIC DATA" in text and "total_charges_inr" in text and "not advice" in text
