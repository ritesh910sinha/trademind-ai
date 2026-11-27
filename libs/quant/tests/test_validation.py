import random
from datetime import date
from decimal import Decimal as D

import pytest

from helpers import CAL, make_bars
from trademind_quant.risk import RiskPolicy
from trademind_quant.validation import (
    deflated_sharpe_ratio, expand_grid, expected_max_sharpe, probabilistic_sharpe_ratio,
    probability_of_backtest_overfitting, walk_forward,
)


def noise(seed, n=400, mu=0.0, sd=0.01):
    rng = random.Random(seed)
    return [rng.gauss(mu, sd) for _ in range(n)]


def test_psr_behaviour():
    assert probabilistic_sharpe_ratio([0.01, -0.01] * 100) == pytest.approx(0.5, abs=0.01)
    strong = noise(1, mu=0.002)
    assert probabilistic_sharpe_ratio(strong) > 0.95
    assert probabilistic_sharpe_ratio([0.01]) is None


def test_dsr_penalises_many_trials():
    returns = noise(2, mu=0.0012)
    few = [0.0, 0.01]
    many = [random.Random(i).gauss(0, 0.05) for i in range(200)]
    assert expected_max_sharpe(many) > expected_max_sharpe(few)
    assert deflated_sharpe_ratio(returns, many) < deflated_sharpe_ratio(returns, few)
    assert deflated_sharpe_ratio(returns, many) <= probabilistic_sharpe_ratio(returns)


def test_pbo_zero_when_skill_persists():
    good = noise(3, mu=0.003)
    trials = {"good": good, **{f"noise{i}": noise(10 + i) for i in range(5)}}
    assert probability_of_backtest_overfitting(trials, partitions=8)["pbo"] < 0.1


def test_pbo_high_when_in_sample_winner_reverses():
    # Each trial is great in exactly one half of the data and bad in the other: the in-sample
    # winner is always the out-of-sample loser.
    up, down = [0.01] * 50 + [-0.01] * 50, [-0.01] * 50 + [0.01] * 50
    rng = random.Random(4)
    trials = {"a": [x + rng.gauss(0, 0.001) for x in up], "b": [x + rng.gauss(0, 0.001) for x in down]}
    result = probability_of_backtest_overfitting(trials, partitions=2)
    assert result["pbo"] == 1.0 and result["combinations"] == 2


def test_pbo_input_checks():
    assert probability_of_backtest_overfitting({"only": noise(5)})["pbo"] is None
    with pytest.raises(ValueError):
        probability_of_backtest_overfitting({"a": noise(1), "b": noise(2)}, partitions=3)


def test_expand_grid():
    assert expand_grid({"b": [1, 2], "a": [10]}) == [{"a": 10, "b": 1}, {"a": 10, "b": 2}]


def test_walk_forward_end_to_end():
    rng = random.Random(9)
    closes, p = [], 100.0
    for _ in range(320):
        p *= 1 + rng.gauss(0.0008, 0.015)
        closes.append(p)
    vols = [100_000 + int(rng.random() * 200_000) for _ in closes]
    bars = make_bars(closes, end=date(2026, 11, 27), volumes=vols)
    policy = RiskPolicy(capital=D("500000"), min_avg_turnover=D("0"))
    report = walk_forward(
        {"RAND": bars}, "breakout", {"lookback": [10, 20]}, CAL, policy,
        start=bars[100].session_date, end=bars[-1].session_date, train_sessions=120, test_sessions=40,
        base_params={"adx_min": 10.0, "volume_mult": 1.0}, pbo_partitions=4,
    )
    assert report.summary["folds"] == len(report.folds) >= 2
    assert report.summary["trials"] == 2 * report.summary["folds"]
    for fold in report.folds:
        assert fold["train"][1] < fold["test"][0]  # test always after train
        assert fold["chosen_params"]["lookback"] in (10, 20)
    assert set(report.summary) >= {"oos_sharpe", "psr", "dsr", "pbo"}
    assert report.summary["pbo"]["trials"] == 2
