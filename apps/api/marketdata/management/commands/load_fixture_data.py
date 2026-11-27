from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from marketdata.models import Instrument, MarketDataSource
from marketdata.providers.fixture import DEMO_INSTRUMENTS, EPOCH, IST, SOURCE_CODE, FixtureProvider
from marketdata.services import ingest_batch


def ensure_fixture_source() -> MarketDataSource:
    source, _ = MarketDataSource.objects.update_or_create(
        code=SOURCE_CODE,
        defaults={
            "provider": "TradeMind synthetic fixture generator",
            "license_reference": "Internal; generated data, no third-party licence.",
            "allowed_use": "Development and testing only. Synthetic prices; not market data.",
            "is_live": False,
            "is_synthetic": True,
            "display_allowed": True,
            "state": MarketDataSource.State.ACTIVE,
        },
    )
    return source


class Command(BaseCommand):
    help = "Create the synthetic fixture source and DEMO* instruments, and load their daily bars. Idempotent."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=365, help="Calendar days to load, ending on --end.")
        parser.add_argument("--end", type=date.fromisoformat, help="Last date to load, YYYY-MM-DD (default: today, IST).")

    def handle(self, *args, **options):
        if options["days"] < 1:
            raise CommandError("--days must be at least 1.")
        today = timezone.now().astimezone(IST).date()
        end = min(options["end"] or today, today)
        start = max(end - timedelta(days=options["days"] - 1), EPOCH)

        source = ensure_fixture_source()
        provider = FixtureProvider()
        total = 0
        for symbol, (name, _) in DEMO_INSTRUMENTS.items():
            instrument, _ = Instrument.objects.update_or_create(
                exchange=Instrument.Exchange.NSE,
                segment=Instrument.Segment.CASH,
                symbol=symbol,
                defaults={"name": name},
            )
            total += ingest_batch(provider.fetch_daily(symbol, start, end), source=source, instrument=instrument)

        self.stdout.write(self.style.SUCCESS(f"Loaded {total} synthetic bars for {len(DEMO_INSTRUMENTS)} instruments ({start} to {end})."))

