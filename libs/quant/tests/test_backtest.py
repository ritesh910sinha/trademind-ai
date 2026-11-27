from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from helpers import CAL, make_bars
from test_strategies import FAST_PULLBACK, pullback_series
from trademind_quant.backtest import BacktestConfig, data_fingerprint, manifest_hash, run_backtest
from trademind_quant.corporate_actions import CorporateAction, adjust_bars
from trademind_quant.costs import CostModel, apply_slippage
from trademind_quant.metrics import max_drawdown, sharpe
from trademind_quant.risk import RiskPolicy
from trademind_quant.strategies import TrendPullback

POLICY = RiskPolicy(capital=D("500000"), min_avg_turnover=D("0"), version="test")
SIGNAL_DAY = date(2026, 11, 26)


# ---- costs ------------------------------------------------------------------


def test_buy_charges_on_one_lakh():
    c = CostModel().buy(D("1000"), 100)  # ₹1,00,000
    assert c.brokerage == D("20.00")  # 0.1% = 100, capped at 20
    assert c.stt == D("100.00")
    assert c.exchange == D("3.07")
    assert c.sebi == D("0.10")
    assert c.stamp == D("15.00")
    assert c.dp == D("0.00")
    assert c.gst == D("4.17")  # 18% of (20 + 3.07 + 0.10)
    assert c.total == D("142.34")


def test_sell_charges_include_dp_and_small_order_brokerage():
    c = CostModel().sell(D("1000"), 100)
    assert c.stamp == D("0.00") and c.dp == D("20.00")
    assert c.gst == D("7.77")  # 18% of (20 + 3.07 + 0.10 + 20)
    small = CostModel().sell(D("50"), 1)
    assert small.brokerage == D("5.00")  # 0.1% of 50 = 0.05, minimum ₹5
    assert small.dp == D("0.00")  # under ₹100 debit value


def test_slippage_is_against_the_trader():
    assert apply_slippage(100.0, D("10"), buy=True) == D("100.10")
    assert apply_slippage(100.0, D("10"), buy=False) == D("99.90")
    assert apply_slippage(100.0, D("12"), buy=True) == D("100.15")  # 100.12 rounded up to tick
    assert apply_slippage(100.0, D("0"), buy=True) == D("100.00")


# ---- corporate actions ---------------------------------------------------------


def test_split_back_adjusts_earlier_bars():
    bars = make_bars([500.0, 510.0, 102.0, 104.0], end=date(2026, 11, 27))
    ex = bars[2].session_date
    adjusted = adjust_bars(bars, [CorporateAction(ex, "split", 1, 5)])
    assert adjusted[0].close == pytest.approx(100.0) and adjusted[0].volume == 500_000
    assert adjusted[2] == bars[2] and adjusted[3] == bars[3]
    bonus = adjust_bars(bars, [CorporateAction(ex, "bonus", 1, 2)])
    assert bonus[1].close == pytest.approx(255.0)
    with pytest.raises(ValueError):
        CorporateAction(ex, "dividend", 1, 1)


# ---- engine -------------------------------------------------------------------


def scenario(next_bars, horizon=10, slippage=D("0")):
    """PULLA gives a candidate on 26 Nov; `next_bars` are (o,h,l,c) for the following sessions."""
    closes = pullback_series() + [100.0] * len(next_bars)
    end = CAL.sessions(date(2026, 11, 27), date(2026, 12, 31))[len(next_bars) - 1].session_date if next_bars else SIGNAL_DAY
    bars = make_bars(closes, end=end)
    k = len(pullback_series())
    for j, (o, h, l, c) in enumerate(next_bars):
        bars[k + j] = replace(bars[k + j], open=o, high=h, low=l, close=c)
    cfg = BacktestConfig(SIGNAL_DAY, end, horizon_sessions=horizon, slippage_bps=slippage)
    return run_backtest({"PULLA": bars}, TrendPullback(**FAST_PULLBACK), CAL, POLICY, cfg), bars


def test_target_trade_with_charges():
    res, _ = scenario([(134.0, 136.0, 132.0, 135.0), (135.0, 152.0, 134.0, 151.0)])
    assert len(res.trades) == 1
    t = res.trades[0]
    assert t["exit_reason"] == "target" and t["entry_price"] == D("134.00") and t["exit_price"] == t["target"]
    assert t["stop"] < t["entry_price"] < t["target"]
    assert t["entry_session"] == date(2026, 11, 27) and t["holding_sessions"] == 2
    assert t["net_pnl"] == t["gross_pnl"] - t["charges"] and t["charges"] > 0
    assert res.metrics["trades"] == 1 and res.metrics["win_rate"] == 1.0
    assert float(res.equity_curve[-1]["equity"]) == pytest.approx(500000 + float(t["net_pnl"]), abs=0.01)


def test_stop_and_same_bar_rule():
    res, _ = scenario([(134.0, 152.0, 120.0, 130.0)])  # touches both on entry day
    assert res.trades[0]["exit_reason"] == "stop" and res.trades[0]["r_multiple"] < 0


def test_gap_below_stop_skips_entry():
    res, _ = scenario([(120.0, 122.0, 118.0, 121.0)])
    assert res.trades == []
    assert res.skipped_entries[0]["reason"] == "gap_below_stop"


def test_gap_through_stop_exits_at_open():
    res, _ = scenario([(134.0, 136.0, 132.0, 135.0), (110.0, 112.0, 108.0, 111.0)])
    t = res.trades[0]
    assert t["exit_reason"] == "gap_stop" and t["exit_price"] == D("110.00")


def test_expiry_and_end_of_test():
    flat = [(134.0, 136.0, 132.0, 134.0)] * 3
    expired, _ = scenario(flat, horizon=2)
    assert expired.trades[0]["exit_reason"] == "expired" and expired.trades[0]["holding_sessions"] == 2
    open_at_end, _ = scenario(flat, horizon=10)
    assert open_at_end.trades[0]["exit_reason"] == "end_of_test"
    assert open_at_end.equity_curve[-1]["positions"] == 0


def test_slippage_worsens_fills():
    no_slip, _ = scenario([(134.0, 136.0, 132.0, 135.0), (135.0, 152.0, 134.0, 151.0)], slippage=D("0"))
    slip, _ = scenario([(134.0, 136.0, 132.0, 135.0), (135.0, 152.0, 134.0, 151.0)], slippage=D("20"))
    assert slip.trades[0]["entry_price"] > no_slip.trades[0]["entry_price"]
    assert slip.trades[0]["net_pnl"] < no_slip.trades[0]["net_pnl"]


def test_risk_gate_sizes_positions():
    res, _ = scenario([(134.0, 136.0, 132.0, 135.0), (135.0, 152.0, 134.0, 151.0)])
    t = res.trades[0]
    assert (t["entry_price"] - t["stop"]) * t["quantity"] <= D("5000")  # 1% of ₹5 lakh
    assert t["entry_price"] * t["quantity"] <= D("100000")  # 20% position cap


def test_no_look_ahead_future_data_changes_nothing():
    path = [(134.0, 136.0, 132.0, 135.0), (135.0, 140.0, 133.0, 139.0)]
    base, bars = scenario(path, horizon=10)
    extra = make_bars([100.0] * 5, end=date(2026, 12, 8))
    future = bars + [replace(b, open=50.0, high=51.0, low=49.0, close=50.0) for b in extra if b.session_date > bars[-1].session_date]
    cfg = BacktestConfig(SIGNAL_DAY, bars[-1].session_date, horizon_sessions=10, slippage_bps=D("0"))
    with_future = run_backtest({"PULLA": future}, TrendPullback(**FAST_PULLBACK), CAL, POLICY, cfg)
    assert with_future.trades == base.trades
    assert with_future.equity_curve == base.equity_curve


def test_reproducible_with_manifest():
    a, bars = scenario([(134.0, 152.0, 132.0, 151.0)])
    b, _ = scenario([(134.0, 152.0, 132.0, 151.0)])
    assert a.trades == b.trades and a.metrics == b.metrics
    assert manifest_hash(a.manifest) == manifest_hash(b.manifest)
    assert a.manifest["data_fingerprint"] == data_fingerprint({"PULLA": bars})
    assert a.manifest["costs"]["version"] == "groww-nse-delivery-2026-03"
    changed, _ = scenario([(134.0, 152.0, 132.0, 150.0)])
    assert changed.manifest["data_fingerprint"] != a.manifest["data_fingerprint"]


def test_invalid_symbols_are_excluded_and_listed():
    good, bars = scenario([(134.0, 136.0, 132.0, 135.0)])
    broken = list(bars)
    broken[5] = replace(broken[5], high=broken[5].low - 1)
    cfg = BacktestConfig(SIGNAL_DAY, bars[-1].session_date, slippage_bps=D("0"))
    res = run_backtest({"PULLA": bars, "BROKEN": broken}, TrendPullback(**FAST_PULLBACK), CAL, POLICY, cfg)
    assert "BROKEN" in res.manifest["excluded"] and res.manifest["universe"] == ["PULLA"]


def test_tradable_window_blocks_entries():
    _, bars = scenario([(134.0, 152.0, 132.0, 151.0)])
    cfg = BacktestConfig(SIGNAL_DAY, bars[-1].session_date, slippage_bps=D("0"))
    res = run_backtest({"PULLA": bars}, TrendPullback(**FAST_PULLBACK), CAL, POLICY, cfg,
                       tradable={"PULLA": (None, date(2026, 11, 25))})
    assert res.trades == []


def test_config_validation():
    with pytest.raises(ValueError):
        BacktestConfig(date(2026, 2, 1), date(2026, 1, 1))
    with pytest.raises(ValueError):
        BacktestConfig(date(2026, 1, 1), date(2026, 2, 1), slippage_bps=D("-1"))


# ---- metrics --------------------------------------------------------------------


def test_metric_helpers():
    assert max_drawdown([100, 120, 90, 130], [None] * 4) == (pytest.approx(0.25), 1)
    assert sharpe([0.01, 0.01]) is None  # zero volatility
    assert sharpe([0.01, -0.01, 0.02]) > 0
