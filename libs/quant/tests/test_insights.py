from datetime import date, timedelta

from trademind_quant.insights import INSUFFICIENT, OK, all_insights, cost_drag, disposition, plan_adherence, revenge_sizing, setup_expectancy


def trade(i, pnl, hold, qty=100, setup="breakout", stop=95.0, exit_price=None, reason="target", planned=None, charges=50.0):
    d = date(2026, 1, 1) + timedelta(days=i * 3)
    return {"entry_date": d, "exit_date": d + timedelta(days=hold), "holding_sessions": hold, "net_pnl": pnl,
            "gross_pnl": pnl + charges, "charges": charges, "r_multiple": pnl / 500, "quantity": qty,
            "planned_quantity": planned, "stop": stop, "exit_price": exit_price if exit_price is not None else 100 + pnl / qty,
            "exit_reason": reason, "setup": setup}


def test_everything_withheld_below_minimum_sample():
    report = all_insights([trade(i, 100, 2) for i in range(5)])
    assert report["closed_trades"] == 5
    assert all(x["status"] == INSUFFICIENT for x in report["insights"])
    assert all("sample_size" in x for x in report["insights"])


def test_disposition_detects_holding_losers():
    trades = [trade(i, 500, 2) for i in range(10)] + [trade(10 + i, -300, 6, reason="stop", exit_price=95) for i in range(10)]
    d = disposition(trades)
    assert d["status"] == OK and d["ratio"] == 3.0 and d["flag"] is True and "3.0×" in d["message"]


def test_plan_adherence_counts_exits_below_stop_and_oversizing():
    trades = [trade(i, 100, 2) for i in range(18)]
    trades += [trade(20, -800, 3, exit_price=90.0, reason="manual"), trade(21, -100, 2, qty=150, planned=100)]
    p = plan_adherence(trades)
    assert p["exits_below_stop"] == 1 and p["oversized_trades"] == 1 and p["flag"] is True


def test_revenge_sizing():
    trades = []
    for i in range(12):
        trades.append(trade(2 * i, -100, 2, qty=100))
        trades.append(trade(2 * i + 1, 200, 2, qty=200))  # always bigger right after a loss
    r = revenge_sizing(trades)
    assert r["status"] == OK and r["ratio"] > 1.25 and r["flag"] is True


def test_setup_expectancy_and_cost_drag():
    trades = [trade(i, 300 if i % 2 else -200, 2) for i in range(24)] + [trade(30 + i, 100, 2, setup="pullback") for i in range(3)]
    setups = {s["key"]: s for s in setup_expectancy(trades)}
    assert setups["setup:breakout"]["status"] == OK and setups["setup:breakout"]["win_rate"] == 0.5
    assert setups["setup:pullback"]["status"] == INSUFFICIENT and setups["setup:pullback"]["sample_size"] == 3
    c = cost_drag(trades)
    assert c["status"] == OK and c["total_charges"] == 27 * 50
