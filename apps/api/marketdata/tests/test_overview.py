from decimal import Decimal as D

import pytest

from signals.tests.conftest import desk, market  # noqa: F401
from tenancy.models import Role

pytestmark = pytest.mark.django_db


def test_market_overview_quotes_stats_and_breadth(desk, market):
    response = desk(Role.VIEWER).get("/api/v1/market/overview")
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["session_date"] == "2026-11-26" and data["source"]["is_synthetic"] is True
    rows = {r["symbol"]: r for r in data["instruments"]}
    assert set(rows) == {"PULLA", "FALLB"}

    fall = rows["FALLB"]
    assert fall["change_pct"] < 0 and fall["trend"] == "downtrend"
    assert D(fall["change"]) == D(fall["last"]) - D(fall["prev_close"])
    assert D(fall["low_52w"]) <= D(fall["last"]) <= D(fall["high_52w"])
    assert fall["sma200"] is None  # only 63 sessions of history
    assert fall["sma50"] is not None and 0 <= fall["rsi14"] <= 100 and D(fall["atr14"]) > 0
    assert len(fall["spark"]) == 30 and fall["spark"][-1] == float(fall["last"])

    pull = rows["PULLA"]
    assert pull["change_pct"] > 0  # the bounce day
    assert data["breadth"]["advancers"] == 1 and data["breadth"]["decliners"] == 1


def test_market_overview_requires_membership(api_client, make_user):
    api_client.force_authenticate(make_user("stranger@example.com"))
    assert api_client.get("/api/v1/market/overview").status_code in (400, 403, 404)
