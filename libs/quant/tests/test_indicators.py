"""Indicator tests: hand-computed cases, invariants, and (if pandas is installed) an
independent pandas implementation of each formula as a cross-check."""
import math
import random

import pytest

from trademind_quant import indicators as ind


def approx_series(actual, expected, tol=1e-9):
    assert len(actual) == len(expected)
    for i, (a, e) in enumerate(zip(actual, expected)):
        if e is None or (isinstance(e, float) and math.isnan(e)):
            assert a is None, f"index {i}: expected warm-up None, got {a}"
        else:
            assert a is not None, f"index {i}: expected {e}, got None"
            assert a == pytest.approx(e, rel=tol, abs=tol), f"index {i}"


def random_ohlcv(n=300, seed=7):
    rng = random.Random(seed)
    price, rows = 100.0, []
    for _ in range(n):
        o = price * (1 + rng.gauss(0, 0.005))
        c = o * (1 + rng.gauss(0.0003, 0.015))
        h = max(o, c) * (1 + rng.random() * 0.01)
        l = min(o, c) * (1 - rng.random() * 0.01)
        rows.append((o, h, l, c, 100_000 + rng.random() * 900_000))
        price = c
    o, h, l, c, v = (list(x) for x in zip(*rows))
    return o, h, l, c, v


# ---- hand-computed -----------------------------------------------------------


def test_sma_simple():
    assert ind.sma([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]


def test_ema_seeded_with_sma():
    # n=3, alpha=0.5: seed = mean(1,2,3)=2, then 2+0.5*(4-2)=3, 3+0.5*(5-3)=4
    assert ind.ema([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]
    assert ind.ema([2, 4, 6, 10], 3) == [None, None, 4.0, 7.0]


def test_rsi_extremes():
    assert ind.rsi(list(range(1, 31)), 14)[-1] == 100.0
    assert ind.rsi(list(range(30, 0, -1)), 14)[-1] == 0.0
    assert ind.rsi([5.0] * 30, 14)[-1] == 50.0
    assert ind.rsi([1.0] * 14, 14) == [None] * 14  # not enough data


def test_rsi_hand_computed_period_2():
    # closes 1,2,1,2: changes +1,-1,+1. Seed (n=2): g=0.5,l=0.5 -> 50. Next: g=(0.5+1)/2=0.75, l=0.25 -> 75
    assert ind.rsi([1, 2, 1, 2], 2) == [None, None, 50.0, 75.0]


def test_bollinger_flat_and_known():
    mid, up, lo = ind.bollinger([10.0] * 25, 20, 2)
    assert mid[-1] == up[-1] == lo[-1] == 10.0
    mid, up, lo = ind.bollinger([1, 2, 3, 4], 4, 1)
    sd = math.sqrt(((1 - 2.5) ** 2 + (2 - 2.5) ** 2 + (3 - 2.5) ** 2 + (4 - 2.5) ** 2) / 4)
    assert mid[-1] == 2.5 and up[-1] == pytest.approx(2.5 + sd) and lo[-1] == pytest.approx(2.5 - sd)


def test_true_range_uses_previous_close():
    tr = ind.true_range([10, 12, 11], [9, 11, 8], [9.5, 11.5, 10])
    assert tr == [1, 2.5, 3.5]


def test_atr_constant_range():
    h = [11.0] * 30
    l = [9.0] * 30
    c = [10.0] * 30
    assert ind.atr(h, l, c, 14)[-1] == pytest.approx(2.0)
    assert ind.atr(h, l, c, 14)[12] is None


def test_adx_strong_uptrend_and_warmup():
    n = 14
    h = [100 + i for i in range(60)]
    l = [99 + i for i in range(60)]
    c = [99.5 + i for i in range(60)]
    a, p, m = ind.adx(h, l, c, n)
    assert a[2 * n - 2] is None and a[2 * n - 1] is not None
    assert p[-1] > 50 and m[-1] == 0.0
    assert a[-1] == pytest.approx(100.0)


def test_anchored_vwap_and_obv():
    v = ind.anchored_vwap([3, 6], [1, 2], [2, 4], [10, 30], anchor=0)
    assert v == [2.0, (2 * 10 + 4 * 30) / 40]
    assert ind.anchored_vwap([3, 6], [1, 2], [2, 4], [10, 30], anchor=1) == [None, 4.0]
    assert ind.obv([1, 2, 2, 1], [10, 20, 30, 40]) == [0, 20, 20, -20]


def test_highest_lowest():
    assert ind.highest([1, 3, 2, 5], 2) == [None, 3, 3, 5]
    assert ind.lowest([1, 3, 2, 5], 2) == [None, 1, 2, 2]


def test_macd_warmup_lengths():
    closes = random_ohlcv(80)[3]
    line, sig, hist = ind.macd(closes)
    assert line[24] is None and line[25] is not None
    assert sig[32] is None and sig[33] is not None
    assert hist[33] == pytest.approx(line[33] - sig[33])


@pytest.mark.parametrize("bad", [[1.0, float("nan"), 2.0], [1.0, float("inf")], [1.0, None]])
def test_rejects_non_finite_inputs(bad):
    with pytest.raises(ValueError):
        ind.sma(bad, 2)


def test_rejects_bad_periods_and_lengths():
    with pytest.raises(ValueError):
        ind.sma([1, 2], 0)
    with pytest.raises(ValueError):
        ind.true_range([1, 2], [1], [1, 2])
    with pytest.raises(ValueError):
        ind.macd([1.0] * 40, fast=26, slow=12)


# ---- invariants on random data --------------------------------------------------


def test_invariants_on_random_data():
    o, h, l, c, v = random_ohlcv()
    for x in ind.rsi(c):
        assert x is None or 0 <= x <= 100
    a, p, m = ind.adx(h, l, c)
    for x in a + p + m:
        assert x is None or 0 <= x <= 100
    for x in ind.atr(h, l, c):
        assert x is None or x > 0
    mid, up, lo = ind.bollinger(c)
    for i in range(len(c)):
        if mid[i] is not None:
            assert lo[i] <= mid[i] <= up[i]


def test_no_look_ahead():
    """Appending future bars must never change an indicator's past values."""
    o, h, l, c, v = random_ohlcv(200)
    k = 150
    pairs = [
        (ind.sma(c[:k], 20), ind.sma(c, 20)),
        (ind.ema(c[:k], 20), ind.ema(c, 20)),
        (ind.rsi(c[:k]), ind.rsi(c)),
        (ind.macd(c[:k])[1], ind.macd(c)[1]),
        (ind.bollinger(c[:k])[1], ind.bollinger(c)[1]),
        (ind.atr(h[:k], l[:k], c[:k]), ind.atr(h, l, c)),
        (ind.adx(h[:k], l[:k], c[:k])[0], ind.adx(h, l, c)[0]),
        (ind.anchored_vwap(h[:k], l[:k], c[:k], v[:k]), ind.anchored_vwap(h, l, c, v)),
    ]
    for short, full in pairs:
        assert short == full[:k]


# ---- independent pandas cross-check --------------------------------------------


@pytest.fixture(scope="module")
def pd():
    return pytest.importorskip("pandas")


def _seeded_ewm(pd, s, n, alpha):
    """Independent formulation: replace the first n values with their mean, then pandas ewm."""
    seeded = s.copy().astype(float)
    seeded.iloc[: n - 1] = float("nan")
    seeded.iloc[n - 1] = s.iloc[:n].mean()
    out = seeded.iloc[n - 1 :].ewm(alpha=alpha, adjust=False).mean()
    return out.reindex(s.index)


def test_cross_check_sma_ema(pd):
    c = pd.Series(random_ohlcv()[3])
    approx_series(ind.sma(list(c), 20), list(c.rolling(20).mean()))
    approx_series(ind.ema(list(c), 20), list(_seeded_ewm(pd, c, 20, 2 / 21)))


def test_cross_check_rsi(pd):
    c = pd.Series(random_ohlcv()[3])
    delta = c.diff()
    gain, loss = delta.clip(lower=0).iloc[1:], (-delta).clip(lower=0).iloc[1:]
    ag = _seeded_ewm(pd, gain.reset_index(drop=True), 14, 1 / 14)
    al = _seeded_ewm(pd, loss.reset_index(drop=True), 14, 1 / 14)
    expected = [None] + list(100 - 100 / (1 + ag / al))
    approx_series(ind.rsi(list(c)), expected)


def test_cross_check_macd(pd):
    c = pd.Series(random_ohlcv()[3])
    line = _seeded_ewm(pd, c, 12, 2 / 13) - _seeded_ewm(pd, c, 26, 2 / 27)
    valid = line.dropna().reset_index(drop=True)
    sig = _seeded_ewm(pd, valid, 9, 2 / 10)
    expected_sig = [None] * 25 + list(sig)
    got_line, got_sig, _ = ind.macd(list(c))
    approx_series(got_line, list(line))
    approx_series(got_sig, expected_sig)


def test_cross_check_bollinger(pd):
    c = pd.Series(random_ohlcv()[3])
    mid = c.rolling(20).mean()
    sd = c.rolling(20).std(ddof=0)
    _, up, lo = ind.bollinger(list(c))
    approx_series(up, list(mid + 2 * sd))
    approx_series(lo, list(mid - 2 * sd))


def test_cross_check_atr_adx(pd):
    import numpy as np

    o, h, l, c, v = random_ohlcv()
    H, L, C = pd.Series(h), pd.Series(l), pd.Series(c)
    prev = C.shift(1)
    tr = pd.concat([H - L, (H - prev).abs(), (L - prev).abs()], axis=1).max(axis=1)
    tr.iloc[0] = H.iloc[0] - L.iloc[0]
    approx_series(ind.atr(h, l, c), list(_seeded_ewm(pd, tr, 14, 1 / 14)))

    up, down = H.diff(), -L.diff()
    pdm = pd.Series(np.where((up > down) & (up > 0), up, 0.0))
    mdm = pd.Series(np.where((down > up) & (down > 0), down, 0.0))
    n = 14

    def wilder_sum(x):  # running sum form: S_n = sum(1..n), S_t = S - S/n + x
        out = [float("nan")] * len(x)
        s = x.iloc[1 : n + 1].sum()
        out[n] = s
        for i in range(n + 1, len(x)):
            s = s - s / n + x.iloc[i]
            out[i] = s
        return pd.Series(out)

    str_, spdm, smdm = wilder_sum(tr), wilder_sum(pdm), wilder_sum(mdm)
    pdi, mdi = 100 * spdm / str_, 100 * smdm / str_
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
    adx_ref = _seeded_ewm(pd, dx.iloc[n:].reset_index(drop=True), n, 1 / n)
    expected_adx = [None] * n + list(adx_ref)
    got_adx, got_p, got_m = ind.adx(h, l, c)
    approx_series(got_p, list(pdi))
    approx_series(got_m, list(mdi))
    approx_series(got_adx, expected_adx, tol=1e-8)
