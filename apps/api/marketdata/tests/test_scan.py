import json
from datetime import UTC, date, datetime
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from trademind_quant.calendar import load_nse_calendar

from marketdata.models import Candle
from marketdata.providers.fixture import FixtureProvider
from marketdata.quant import candle_to_bar, load_universe

pytestmark = pytest.mark.django_db

# A session that has closed whenever these tests run (CI may run during market hours).
AS_OF = "2026-11-26T16:30:00+05:30"  # after Thursday's close


def run(*args):
    out = StringIO()
    call_command("run_scan", *args, stdout=out)
    return out.getvalue()


@pytest.fixture
def fixture_data():
    call_command("load_fixture_data", days=400, end=date(2026, 11, 26), stdout=StringIO())


def test_fixture_follows_nse_calendar():
    bars = FixtureProvider().fetch_daily("DEMOALPHA", date(2026, 11, 20), date(2026, 11, 27),
                                         now=datetime(2026, 11, 28, tzinfo=UTC)).bars
    days = [b.start_at.date() for b in bars]
    assert date(2026, 11, 24) not in days  # Guru Nanak Jayanti
    assert days == [date(2026, 11, d) for d in (20, 23, 25, 26, 27)]


def test_fixture_includes_special_sessions_with_their_times():
    bars = FixtureProvider().fetch_daily("DEMOALPHA", date(2026, 11, 6), date(2026, 11, 9),
                                         now=datetime(2026, 11, 28, tzinfo=UTC)).bars
    muhurat = next(b for b in bars if b.start_at.date() == date(2026, 11, 8))
    assert "muhurat_session" in muhurat.quality_flags
    assert muhurat.start_at == datetime(2026, 11, 8, 8, 50, tzinfo=UTC)  # 14:20 IST


def test_fixture_never_emits_unclosed_sessions():
    during_session = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)
    bars = FixtureProvider().fetch_daily("DEMOALPHA", date(2026, 11, 20), date(2026, 11, 27), now=during_session).bars
    assert bars[-1].start_at.date() == date(2026, 11, 26)


def test_fixture_flags_dates_beyond_calendar_coverage():
    bars = FixtureProvider().fetch_daily("DEMOALPHA", date(2027, 1, 4), date(2027, 1, 8),
                                         now=datetime(2027, 2, 1, tzinfo=UTC)).bars
    assert len(bars) == 5
    assert all("calendar_unverified" in b.quality_flags for b in bars)


def test_candle_to_bar_and_universe_respect_as_of(fixture_data):
    from marketdata.models import Instrument, MarketDataSource

    source = MarketDataSource.objects.get(code="fixture")
    inst = Instrument.objects.get(symbol="DEMOALPHA")
    candle = Candle.objects.filter(instrument=inst).order_by("-start_at").first()
    bar = candle_to_bar(candle)
    assert bar.close == float(candle.close)

    as_of = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
    universe = load_universe(source, [inst], as_of=as_of, lookback=50)
    bars = universe["DEMOALPHA"]
    assert len(bars) == 50
    assert all(b.end_at <= as_of for b in bars)
    assert bars == sorted(bars, key=lambda b: b.start_at)
    cal = load_nse_calendar()
    assert bars[-1].session_date == cal.latest_closed_session(as_of).session_date


def test_run_scan_text_output(fixture_data):
    out = run("--strategy", "breakout", "--as-of", AS_OF)
    assert "breakout v1" in out
    assert "SYNTHETIC DATA" in out
    for symbol in ("DEMOALPHA", "DEMOBETA", "DEMOGAMMA"):
        assert symbol in out
    assert "not investment advice" in out


def test_run_scan_json_is_complete_and_reproducible(fixture_data):
    a = json.loads(run("--strategy", "trend_pullback", "--as-of", AS_OF, "--json"))
    b = json.loads(run("--strategy", "trend_pullback", "--as-of", AS_OF, "--json"))
    assert a == b
    assert a["expected_session"] == "2026-11-26"
    assert len(a["outcomes"]) == 3
    assert sum(a["counts"].values()) == 3
    for o in a["outcomes"]:
        assert o["skip_reason"] is None, o["detail"]
        assert o["last_session"] == "2026-11-26"
        assert o["result"]["status"] in {"candidate", "no_signal"}


def test_run_scan_param_override_changes_config_hash(fixture_data):
    a = json.loads(run("--strategy", "breakout", "--as-of", AS_OF, "--json"))
    b = json.loads(run("--strategy", "breakout", "--as-of", AS_OF, "--json", "--param", "lookback=55"))
    assert a["strategy"]["config_hash"] != b["strategy"]["config_hash"]
    assert b["strategy"]["params"]["lookback"] == 55


def test_run_scan_reports_stale_data(fixture_data):
    later = "2026-12-04T16:30:00+05:30"  # a week after the last loaded bar
    out = json.loads(run("--strategy", "breakout", "--as-of", later, "--json"))
    assert {o["skip_reason"] for o in out["outcomes"]} == {"stale_data"}


def test_run_scan_input_errors(fixture_data):
    with pytest.raises(CommandError, match="timezone"):
        run("--strategy", "breakout", "--as-of", "2026-11-27T16:30:00")
    with pytest.raises(CommandError, match="Unknown parameters"):
        run("--strategy", "breakout", "--param", "nope=1", "--as-of", AS_OF)
    with pytest.raises(CommandError, match="No active data source"):
        run("--strategy", "breakout", "--source", "missing", "--as-of", AS_OF)
    with pytest.raises(CommandError, match="no verified data"):
        run("--strategy", "breakout", "--as-of", "2027-03-01T16:30:00+05:30")
