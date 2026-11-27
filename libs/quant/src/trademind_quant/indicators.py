"""Technical indicators. Pure functions, no I/O, no look-ahead.

Every function returns a list aligned with its input: element i uses only inputs 0..i, and is
None during the warm-up period. Definitions follow the common textbook forms:

- EMA is seeded with the SMA of the first n values, then alpha = 2 / (n + 1).
- RSI, ATR and ADX use Wilder smoothing (alpha = 1 / n), seeded with simple averages.
- Bollinger Bands use the population standard deviation.
"""
from collections.abc import Sequence
from math import isfinite, sqrt

Series = list[float | None]


def _check_period(n: int) -> None:
    if not isinstance(n, int) or n < 1:
        raise ValueError(f"period must be a positive integer, got {n!r}")


def _check_finite(values: Sequence[float], name: str = "values") -> None:
    for v in values:
        if v is None or not isfinite(v):
            raise ValueError(f"{name} must be finite numbers; got {v!r}")


def _check_same_length(*seqs: Sequence) -> None:
    if len({len(s) for s in seqs}) > 1:
        raise ValueError("input series must have the same length")


def sma(values: Sequence[float], n: int) -> Series:
    _check_period(n)
    _check_finite(values)
    out: Series = [None] * len(values)
    window_sum = 0.0
    for i, v in enumerate(values):
        window_sum += v
        if i >= n:
            window_sum -= values[i - n]
        if i >= n - 1:
            out[i] = window_sum / n
    return out


def _ema_on_valid_suffix(values: Sequence[float | None], n: int, alpha: float) -> Series:
    """EMA over the run of values starting at the first non-None entry, SMA-seeded."""
    out: Series = [None] * len(values)
    start = next((i for i, v in enumerate(values) if v is not None), None)
    if start is None:
        return out
    if any(v is None for v in values[start:]):
        raise ValueError("values must not contain gaps after the first valid value")
    if len(values) - start < n:
        return out
    seed_index = start + n - 1
    prev = sum(values[start : seed_index + 1]) / n  # type: ignore[arg-type]
    out[seed_index] = prev
    for i in range(seed_index + 1, len(values)):
        prev = prev + alpha * (values[i] - prev)  # type: ignore[operator]
        out[i] = prev
    return out


def ema(values: Sequence[float], n: int) -> Series:
    _check_period(n)
    _check_finite(values)
    return _ema_on_valid_suffix(values, n, 2.0 / (n + 1))


def wilder(values: Sequence[float | None], n: int) -> Series:
    """Wilder's smoothing (RMA): SMA seed, then prev + (x - prev) / n."""
    _check_period(n)
    return _ema_on_valid_suffix(values, n, 1.0 / n)


def rsi(closes: Sequence[float], n: int = 14) -> Series:
    _check_period(n)
    _check_finite(closes, "closes")
    out: Series = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains: list[float | None] = [None]
    losses: list[float | None] = [None]
    for i in range(1, len(closes)):
        change = closes[i] - closes[i - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    avg_gain = wilder(gains, n)
    avg_loss = wilder(losses, n)
    for i in range(n, len(closes)):
        g, l = avg_gain[i], avg_loss[i]
        if l == 0 and g == 0:
            out[i] = 50.0
        elif l == 0:
            out[i] = 100.0
        else:
            out[i] = 100.0 - 100.0 / (1.0 + g / l)  # type: ignore[operator]
    return out


def macd(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Series, Series, Series]:
    """Returns (macd_line, signal_line, histogram)."""
    for p in (fast, slow, signal):
        _check_period(p)
    if fast >= slow:
        raise ValueError("fast period must be shorter than slow period")
    fast_ema, slow_ema = ema(closes, fast), ema(closes, slow)
    line: Series = [f - s if f is not None and s is not None else None for f, s in zip(fast_ema, slow_ema)]
    sig = _ema_on_valid_suffix(line, signal, 2.0 / (signal + 1))
    hist: Series = [m - s if m is not None and s is not None else None for m, s in zip(line, sig)]
    return line, sig, hist


def bollinger(closes: Sequence[float], n: int = 20, k: float = 2.0) -> tuple[Series, Series, Series]:
    """Returns (middle, upper, lower) using the population standard deviation."""
    _check_period(n)
    _check_finite(closes, "closes")
    mid = sma(closes, n)
    upper: Series = [None] * len(closes)
    lower: Series = [None] * len(closes)
    for i in range(n - 1, len(closes)):
        window = closes[i - n + 1 : i + 1]
        mean = mid[i]
        sd = sqrt(sum((x - mean) ** 2 for x in window) / n)  # type: ignore[operator]
        upper[i] = mean + k * sd  # type: ignore[operator]
        lower[i] = mean - k * sd  # type: ignore[operator]
    return mid, upper, lower


def true_range(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]) -> list[float]:
    _check_same_length(highs, lows, closes)
    for name, s in (("highs", highs), ("lows", lows), ("closes", closes)):
        _check_finite(s, name)
    out = []
    for i in range(len(highs)):
        if i == 0:
            out.append(highs[0] - lows[0])
        else:
            prev = closes[i - 1]
            out.append(max(highs[i] - lows[i], abs(highs[i] - prev), abs(lows[i] - prev)))
    return out


def atr(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 14) -> Series:
    return wilder(true_range(highs, lows, closes), n)


def adx(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 14) -> tuple[Series, Series, Series]:
    """Wilder's ADX. Returns (adx, plus_di, minus_di). DI from index n, ADX from index 2n - 1."""
    _check_period(n)
    tr = true_range(highs, lows, closes)
    size = len(highs)
    plus_di: Series = [None] * size
    minus_di: Series = [None] * size
    adx_out: Series = [None] * size
    if size <= n:
        return adx_out, plus_di, minus_di

    plus_dm, minus_dm = [0.0] * size, [0.0] * size
    for i in range(1, size):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0

    # Wilder running sums over indices 1..n, then S = S - S/n + x.
    s_tr = sum(tr[1 : n + 1])
    s_plus = sum(plus_dm[1 : n + 1])
    s_minus = sum(minus_dm[1 : n + 1])
    dx: list[float | None] = [None] * size
    for i in range(n, size):
        if i > n:
            s_tr = s_tr - s_tr / n + tr[i]
            s_plus = s_plus - s_plus / n + plus_dm[i]
            s_minus = s_minus - s_minus / n + minus_dm[i]
        p = 100.0 * s_plus / s_tr if s_tr else 0.0
        m = 100.0 * s_minus / s_tr if s_tr else 0.0
        plus_di[i], minus_di[i] = p, m
        dx[i] = 100.0 * abs(p - m) / (p + m) if (p + m) else 0.0

    first = 2 * n - 1
    if size > first:
        prev = sum(dx[n : first + 1]) / n  # type: ignore[arg-type]
        adx_out[first] = prev
        for i in range(first + 1, size):
            prev = (prev * (n - 1) + dx[i]) / n  # type: ignore[operator]
            adx_out[i] = prev
    return adx_out, plus_di, minus_di


def anchored_vwap(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], volumes: Sequence[float], anchor: int = 0
) -> Series:
    """Volume-weighted average of typical price (H+L+C)/3 from bar `anchor` onwards.

    Daily bars have no intraday VWAP, so swing workflows anchor it to an event (a swing low,
    a breakout day, results day).
    """
    _check_same_length(highs, lows, closes, volumes)
    if not 0 <= anchor < max(len(closes), 1):
        raise ValueError("anchor index out of range")
    out: Series = [None] * len(closes)
    pv = vol = 0.0
    for i in range(anchor, len(closes)):
        typical = (highs[i] + lows[i] + closes[i]) / 3.0
        pv += typical * volumes[i]
        vol += volumes[i]
        out[i] = pv / vol if vol else None
    return out


def obv(closes: Sequence[float], volumes: Sequence[float]) -> list[float]:
    _check_same_length(closes, volumes)
    out: list[float] = []
    total = 0.0
    for i in range(len(closes)):
        if i > 0:
            if closes[i] > closes[i - 1]:
                total += volumes[i]
            elif closes[i] < closes[i - 1]:
                total -= volumes[i]
        out.append(total)
    return out


def highest(values: Sequence[float], n: int) -> Series:
    _check_period(n)
    return [max(values[i - n + 1 : i + 1]) if i >= n - 1 else None for i in range(len(values))]


def lowest(values: Sequence[float], n: int) -> Series:
    _check_period(n)
    return [min(values[i - n + 1 : i + 1]) if i >= n - 1 else None for i in range(len(values))]
