from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction

from marketdata.management.commands.load_fixture_data import ensure_fixture_source
from marketdata.models import Candle, Instrument, MarketDataSource
from marketdata.providers.base import ProviderBar, ProviderBatch
from marketdata.providers.fixture import FixtureProvider, session_bounds
from marketdata.services import InvalidBatchError, ingest_batch
from tenancy.models import Role

# ---- fixture provider (pure, no database) ----------------------------------


def test_fixture_is_deterministic_and_range_independent():
    provider = FixtureProvider()
    full = provider.fetch_daily("DEMOALPHA", date(2025, 1, 1), date(2025, 3, 31)).bars
    again = provider.fetch_daily("DEMOALPHA", date(2025, 1, 1), date(2025, 3, 31)).bars
    part = provider.fetch_daily("DEMOALPHA", date(2025, 2, 1), date(2025, 2, 28)).bars

    assert full == again
    assert set(part) <= set(full)
    assert len(part) > 0


def test_fixture_bars_are_valid_and_on_tick():
    bars = FixtureProvider().fetch_daily("DEMOGAMMA", date(2025, 1, 1), date(2025, 12, 31)).bars
    assert len(bars) > 240  # 249 NSE sessions in 2025
    for bar in bars:
        assert bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
        assert bar.low > 0 and bar.volume > 0
        for price in (bar.open, bar.high, bar.low, bar.close):
            assert (price / Decimal("0.05")) % 1 == 0
        assert "synthetic" in bar.quality_flags


def test_fixture_session_times_are_ist():
    start, end = session_bounds(date(2025, 6, 2))
    assert start == datetime(2025, 6, 2, 3, 45, tzinfo=UTC)  # 09:15 IST
    assert end == datetime(2025, 6, 2, 10, 0, tzinfo=UTC)  # 15:30 IST


def test_fixture_has_no_weekend_sessions():
    bars = FixtureProvider().fetch_daily("DEMOBETA", date(2025, 6, 2), date(2025, 6, 8)).bars
    assert [b.start_at for b in bars] == [session_bounds(date(2025, 6, d))[0] for d in range(2, 7)]


def test_fixture_rejects_unknown_symbol_and_bad_range():
    with pytest.raises(KeyError):
        FixtureProvider().fetch_daily("RELIANCE", date(2025, 1, 1), date(2025, 1, 2))
    with pytest.raises(ValueError):
        FixtureProvider().fetch_daily("DEMOALPHA", date(2025, 1, 2), date(2025, 1, 1))


# ---- ingestion and constraints ---------------------------------------------


@pytest.fixture
def source(db):
    return ensure_fixture_source()


@pytest.fixture
def instrument(db):
    return Instrument.objects.create(symbol="DEMOALPHA", name="Demo Alpha")


def make_bar(day, o="100", h="105", l="95", c="102", volume=1000):
    s, e = session_bounds(day)
    return ProviderBar(s, e, Decimal(o), Decimal(h), Decimal(l), Decimal(c), volume)


def make_batch(*bars, source_code="fixture"):
    return ProviderBatch(source_code, "DEMOALPHA", "1d", datetime(2025, 7, 1, tzinfo=UTC), tuple(bars))


@pytest.mark.django_db
def test_ingest_stores_provenance_and_is_idempotent(source, instrument):
    batch = make_batch(make_bar(date(2025, 6, 2)), make_bar(date(2025, 6, 3)))
    assert ingest_batch(batch, source=source, instrument=instrument) == 2
    assert ingest_batch(batch, source=source, instrument=instrument) == 2

    assert Candle.objects.count() == 2
    candle = Candle.objects.first()
    assert candle.source == source
    assert candle.received_at == datetime(2025, 7, 1, tzinfo=UTC)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "bars, message",
    [
        ((make_bar(date(2025, 6, 2), h="90"),), "inconsistent OHLC"),
        ((make_bar(date(2025, 6, 2), l="-1"),), "prices must be positive"),
        ((make_bar(date(2025, 6, 2), volume=-5),), "negative volume"),
        ((make_bar(date(2025, 6, 3)), make_bar(date(2025, 6, 2))), "out-of-order"),
        ((make_bar(date(2025, 6, 2)), make_bar(date(2025, 6, 2))), "duplicate"),
    ],
)
def test_invalid_batches_are_rejected_whole(source, instrument, bars, message):
    with pytest.raises(InvalidBatchError, match=message):
        ingest_batch(make_batch(*bars), source=source, instrument=instrument)
    assert Candle.objects.count() == 0


@pytest.mark.django_db
def test_ingest_rejects_mismatched_or_disabled_source(source, instrument):
    with pytest.raises(InvalidBatchError, match="does not match"):
        ingest_batch(make_batch(make_bar(date(2025, 6, 2)), source_code="other"), source=source, instrument=instrument)
    source.state = MarketDataSource.State.DISABLED
    source.save()
    with pytest.raises(InvalidBatchError, match="disabled"):
        ingest_batch(make_batch(make_bar(date(2025, 6, 2))), source=source, instrument=instrument)


@pytest.mark.django_db
def test_database_rejects_inconsistent_candle(source, instrument):
    s, e = session_bounds(date(2025, 6, 2))
    with pytest.raises(IntegrityError), transaction.atomic():
        Candle.objects.create(
            source=source, instrument=instrument, interval="1d", start_at=s, end_at=e,
            open=100, high=90, low=95, close=100, volume=1, received_at=e,
        )


@pytest.mark.django_db
def test_load_fixture_data_command_is_idempotent():
    call_command("load_fixture_data", days=30)
    first = Candle.objects.count()
    call_command("load_fixture_data", days=30)

    assert first > 0
    assert Candle.objects.count() == first
    assert Instrument.objects.filter(symbol__startswith="DEMO").count() == 3
    assert MarketDataSource.objects.get(code="fixture").is_synthetic


# ---- API -------------------------------------------------------------------


@pytest.fixture
def member_client(api_client, make_user, make_tenant, make_membership):
    user = make_user("viewer@example.com")
    make_membership(user, make_tenant(), Role.VIEWER)
    api_client.force_authenticate(user)
    return api_client


@pytest.mark.django_db
def test_market_endpoints_require_login(api_client):
    assert api_client.get("/api/v1/instruments").status_code in (401, 403)
    assert api_client.get("/api/v1/candles").status_code in (401, 403)


@pytest.mark.django_db
def test_market_endpoints_require_a_tenant(api_client, make_user):
    api_client.force_authenticate(make_user("loner@example.com"))
    assert api_client.get("/api/v1/instruments").status_code == 404


@pytest.mark.django_db
def test_instruments_list_and_filter(member_client):
    call_command("load_fixture_data", days=5)
    body = member_client.get("/api/v1/instruments").json()
    assert [i["symbol"] for i in body["results"]] == ["DEMOALPHA", "DEMOBETA", "DEMOGAMMA"]
    assert body["results"][0]["tick_size"] == "0.0500"

    filtered = member_client.get("/api/v1/instruments", {"symbol": "demob"}).json()
    assert [i["symbol"] for i in filtered["results"]] == ["DEMOBETA"]


@pytest.mark.django_db
def test_candles_include_provenance_and_string_decimals(member_client, source, instrument):
    ingest_batch(make_batch(make_bar(date(2025, 6, 2)), make_bar(date(2025, 6, 3))), source=source, instrument=instrument)

    response = member_client.get(
        "/api/v1/candles", {"instrument": str(instrument.id), "start": "2025-06-01", "end": "2025-06-02"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source"]["code"] == "fixture"
    assert body["source"]["is_synthetic"] is True
    assert body["as_of"].startswith("2025-07-01")
    assert len(body["candles"]) == 1
    assert body["candles"][0]["close"] == "102.0000"


@pytest.mark.django_db
def test_candles_hidden_when_source_not_displayable(member_client, source, instrument):
    source.display_allowed = False
    source.save()
    response = member_client.get(
        "/api/v1/candles", {"instrument": str(instrument.id), "start": "2025-06-01", "end": "2025-06-30"}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "source_not_found"


@pytest.mark.django_db
def test_candles_validate_parameters(member_client, instrument):
    response = member_client.get(
        "/api/v1/candles", {"instrument": str(instrument.id), "start": "2025-06-30", "end": "2025-06-01"}
    )
    assert response.status_code == 400
    assert "end" in response.json()["error"]["details"]

    assert member_client.get("/api/v1/candles", {"start": "2025-06-01"}).status_code == 400


@pytest.mark.django_db
def test_candles_unknown_instrument(member_client, source):
    import uuid

    response = member_client.get(
        "/api/v1/candles", {"instrument": str(uuid.uuid4()), "start": "2025-06-01", "end": "2025-06-02"}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "instrument_not_found"


def test_daily_bounds_cover_whole_ist_days():
    from marketdata.views import _ist_day_bounds

    lower, upper = _ist_day_bounds(date(2025, 6, 2), date(2025, 6, 2))
    assert upper - lower == timedelta(days=1)
    assert lower.astimezone(UTC) == datetime(2025, 6, 1, 18, 30, tzinfo=UTC)
