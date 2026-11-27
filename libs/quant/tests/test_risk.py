from decimal import Decimal as D

import pytest

from trademind_quant.risk import PortfolioState, RiskPolicy, average_turnover, evaluate
from trademind_quant.strategies.base import Levels

POLICY = RiskPolicy(capital=D("500000"), version="v1")  # ₹5 lakh, 1% risk = ₹5,000 per trade
LIQUID = D("50000000")


def lv(entry="200", stop="190", target="220"):
    return Levels(D(entry), D(stop), D(target))


def test_sizes_by_risk_budget():
    d = evaluate("ABC", lv(), POLICY, PortfolioState(), avg_turnover=LIQUID)
    assert d.accepted, d.reasons
    assert d.quantity == 500  # ₹5,000 risk / ₹10 per share
    assert d.risk_amount == D("5000.00")
    assert d.position_value == D("100000.00")  # 20% cap = ₹1,00,000 exactly
    assert d.policy_version == "v1"


def test_position_cap_and_cash_limit_quantity():
    tight = evaluate("ABC", lv("200", "199", "203"), POLICY, PortfolioState(), avg_turnover=LIQUID)
    assert tight.quantity == 500  # risk allows 5,000 shares; 20% cap allows 500
    low_cash = evaluate("ABC", lv(), POLICY, PortfolioState(available_cash=D("30000")), avg_turnover=LIQUID)
    assert low_cash.quantity == 150


def test_lot_size_rounding():
    d = evaluate("ABC", lv(), POLICY, PortfolioState(), avg_turnover=LIQUID, lot_size=75)
    assert d.quantity == 450


@pytest.mark.parametrize(
    "kwargs, reason",
    [
        (dict(levels=lv("200", "190", "205")), "reward_to_risk"),
        (dict(levels=lv("200", "170", "290")), "stop_distance"),
        (dict(levels=lv("15", "14", "17")), "min_price"),
        (dict(avg_turnover=D("100000")), "liquidity"),
        (dict(avg_turnover=None), "liquidity"),
        (dict(state=PortfolioState(open_positions=5)), "open_positions"),
        (dict(state=PortfolioState(held_symbols=frozenset({"ABC"}))), "not_already_held"),
        (dict(state=PortfolioState(available_cash=D("100"))), "quantity_at_least_one_lot"),
        (dict(policy=RiskPolicy(capital=D("500000"), kill_switch=True)), "kill_switch_off"),
        (dict(levels=None), "has_price_levels"),
        (dict(state=PortfolioState(realized_pnl_today=D("-10000"))), "daily_loss_limit"),
    ],
)
def test_every_rule_can_reject(kwargs, reason):
    args = dict(levels=lv(), policy=POLICY, state=PortfolioState(), avg_turnover=LIQUID) | kwargs
    d = evaluate("ABC", args["levels"], args["policy"], args["state"], avg_turnover=args["avg_turnover"])
    assert not d.accepted
    assert reason in d.reasons
    assert d.quantity == 0 and d.risk_amount == 0


def test_all_failures_are_listed_not_just_the_first():
    d = evaluate("ABC", lv("15", "10", "16"), RiskPolicy(capital=D("500000"), kill_switch=True),
                 PortfolioState(open_positions=9), avg_turnover=None)
    assert {"kill_switch_off", "reward_to_risk", "stop_distance", "min_price", "liquidity", "open_positions"} <= set(d.reasons)


def test_portfolio_state_accumulates():
    s = PortfolioState().with_position("ABC", D("100000"), D("500000"))
    assert s.open_positions == 1 and "ABC" in s.held_symbols and s.available_cash == D("400000")


def test_policy_validation():
    with pytest.raises(ValueError):
        RiskPolicy(capital=D("0"))
    with pytest.raises(ValueError):
        RiskPolicy(capital=D("1000"), risk_per_trade_pct=D("10"))


def test_average_turnover():
    assert average_turnover([100.0, 200.0], [10, 20]) == D("2500")
    assert average_turnover([], []) is None


def test_decision_serialises():
    d = evaluate("ABC", lv(), POLICY, PortfolioState(), avg_turnover=LIQUID).to_dict()
    assert d["accepted"] is True and d["quantity"] == 500
    assert {c["name"] for c in d["checks"]} >= {"reward_to_risk", "liquidity", "kill_switch_off"}


def test_daily_loss_limit_boundary():
    just_under = PortfolioState(realized_pnl_today=D("-9999.99"))  # limit is 2% of ₹5 lakh = ₹10,000
    assert evaluate("ABC", lv(), POLICY, just_under, avg_turnover=LIQUID).accepted
    assert PortfolioState(realized_pnl_today=D("-5")).with_position("X", D("1"), D("10")).realized_pnl_today == D("-5")
