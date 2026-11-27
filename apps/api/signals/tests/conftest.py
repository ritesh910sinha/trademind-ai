from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from trademind_quant.calendar import load_nse_calendar

from marketdata.management.commands.load_fixture_data import ensure_fixture_source
from marketdata.models import Instrument
from marketdata.providers.base import ProviderBar, ProviderBatch
from marketdata.services import ingest_batch
from tenancy.models import Role

CAL = load_nse_calendar()
LAST_SESSION = date(2026, 11, 26)
AS_OF = datetime.fromisoformat("2026-11-26T16:30:00+05:30")
FAST_PULLBACK = {"sma_fast": 10, "sma_slow": 30, "pullback_ema": 5, "rsi_low": 35.0, "rsi_high": 65.0}
POLICY = {
    "capital": "500000", "risk_per_trade_pct": "1.00", "max_position_pct": "20", "max_open_positions": 5,
    "min_reward_risk": "1.5", "max_stop_distance_pct": "10", "min_price": "20", "min_avg_turnover": "10000000",
}


def pullback_closes():
    """Choppy uptrend, a two-day dip and a bounce: a trend_pullback candidate with FAST_PULLBACK."""
    closes, price = [], 100.0
    for i in range(60):
        price *= 1.02 if i % 2 == 0 else 0.99
        closes.append(price)
    top = closes[-1]
    return closes + [top * 0.99, top * 0.98, top * 0.995]


def sessions_ending(end: date, count: int):
    found, day = [], end
    while len(found) < count:
        s = CAL.session(day)
        if s:
            found.append(s)
        day -= timedelta(days=1)
    return list(reversed(found))


def add_candles(symbol: str, closes: list[float], end: date = LAST_SESSION, volume: int = 100_000, ohlc=None):
    source = ensure_fixture_source()
    instrument, _ = Instrument.objects.get_or_create(symbol=symbol, defaults={"name": f"{symbol} test"})
    bars, prev = [], closes[0]
    for i, (s, c) in enumerate(zip(sessions_ending(end, len(closes)), closes)):
        if ohlc and ohlc[i]:
            o, h, l, c = ohlc[i]
        else:
            o, h, l = prev, max(prev, c) * 1.01, min(prev, c) * 0.99
        q = lambda x: Decimal(str(round(x, 2)))  # noqa: E731
        bars.append(ProviderBar(s.open_at, s.close_at, q(o), q(h), q(l), q(c), volume))
        prev = c
    ingest_batch(ProviderBatch("fixture", symbol, "1d", AS_OF, tuple(bars)), source=source, instrument=instrument)
    return instrument


@pytest.fixture
def desk(api_client, make_user, make_tenant, make_membership):
    """A tenant with an owner, an analyst and a viewer; returns a helper to act as each."""
    tenant = make_tenant("Desk A")
    users = {}
    for role in (Role.OWNER, Role.ANALYST, Role.VIEWER):
        users[role] = make_user(f"{role}@desk-a.example")
        make_membership(users[role], tenant, role)

    def act(role):
        api_client.force_authenticate(users[role])
        return api_client

    act.tenant, act.users = tenant, users
    return act


@pytest.fixture
def market(db):
    """One candidate (PULLA) and one non-candidate (FALLB) with history to 26 Nov 2026."""
    add_candles("PULLA", pullback_closes())
    add_candles("FALLB", [200 * 0.99**i for i in range(63)])
    return ensure_fixture_source()
