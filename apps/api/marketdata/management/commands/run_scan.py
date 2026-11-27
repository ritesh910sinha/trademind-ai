import json
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from trademind_quant.calendar import CalendarCoverageError, load_nse_calendar
from trademind_quant.scanner import scan
from trademind_quant.strategies import REGISTRY, get_strategy

from marketdata.models import Instrument, MarketDataSource
from marketdata.quant import load_universe


def _parse_param(raw: str) -> tuple[str, object]:
    if "=" not in raw:
        raise CommandError(f"--param must look like name=value, got '{raw}'")
    name, value = raw.split("=", 1)
    for cast in (int, float):
        try:
            return name, cast(value)
        except ValueError:
            continue
    return name, value


class Command(BaseCommand):
    help = (
        "Run a strategy over stored daily candles as of a point in time and print the results. "
        "Read-only: nothing is stored (signals arrive in Stage 4). Output is research, not advice."
    )

    def add_arguments(self, parser):
        parser.add_argument("--strategy", required=True, choices=sorted(REGISTRY))
        parser.add_argument("--as-of", help="ISO 8601 timestamp with timezone (default: now).")
        parser.add_argument("--source", default="fixture", help="Market data source code.")
        parser.add_argument("--symbols", nargs="*", help="Limit to these symbols.")
        parser.add_argument("--param", action="append", default=[], help="Strategy parameter override, name=value.")
        parser.add_argument("--max-stale-sessions", type=int, default=0)
        parser.add_argument("--json", action="store_true", help="Print the full report as JSON.")

    def handle(self, *args, **opts):
        as_of = timezone.now()
        if opts["as_of"]:
            try:
                as_of = datetime.fromisoformat(opts["as_of"])
            except ValueError as exc:
                raise CommandError(f"Invalid --as-of: {exc}") from None
            if as_of.tzinfo is None:
                raise CommandError("--as-of must include a timezone, e.g. 2026-11-27T16:00:00+05:30")

        try:
            strategy = get_strategy(opts["strategy"], **dict(_parse_param(p) for p in opts["param"]))
        except ValueError as exc:
            raise CommandError(str(exc)) from None

        source = MarketDataSource.objects.filter(code=opts["source"], state=MarketDataSource.State.ACTIVE).first()
        if source is None:
            raise CommandError(f"No active data source '{opts['source']}'. Try: python manage.py load_fixture_data")

        instruments = Instrument.objects.all().order_by("symbol")
        if opts["symbols"]:
            instruments = instruments.filter(symbol__in=[s.upper() for s in opts["symbols"]])

        universe = load_universe(source, instruments, as_of=as_of, lookback=strategy.required_bars() + 10)
        try:
            report = scan(
                universe, strategy, as_of, load_nse_calendar(),
                ticks={i.symbol: i.tick_size for i in instruments},
                max_stale_sessions=opts["max_stale_sessions"],
            )
        except CalendarCoverageError as exc:
            raise CommandError(str(exc)) from None

        if opts["json"]:
            self.stdout.write(json.dumps(self._as_dict(report, source), indent=2, default=str))
            return
        self._print(report, source)

    def _as_dict(self, report, source) -> dict:
        return {
            "as_of": report.as_of.isoformat(),
            "expected_session": report.expected_session.isoformat(),
            "calendar_version": report.calendar_version,
            "strategy": report.strategy,
            "source": {"code": source.code, "is_synthetic": source.is_synthetic},
            "counts": report.counts(),
            "outcomes": [
                {
                    "symbol": o.symbol,
                    "last_session": o.last_session.isoformat() if o.last_session else None,
                    "skip_reason": o.skip_reason,
                    "detail": o.detail,
                    "result": o.result.to_dict() if o.result else None,
                }
                for o in report.outcomes
            ],
        }

    def _print(self, report, source):
        s = report.strategy
        self.stdout.write(f"{s['name']} v{s['version']} [{s['config_hash']}] as of {report.as_of.isoformat()}")
        self.stdout.write(f"Expected session: {report.expected_session}   Source: {source.code}"
                          + ("  (SYNTHETIC DATA)" if source.is_synthetic else ""))
        for o in report.outcomes:
            if o.result is None:
                self.stdout.write(f"  {o.symbol:<12} skipped: {o.skip_reason} — {o.detail}")
                continue
            r = o.result
            line = f"  {o.symbol:<12} {r.status}"
            if r.levels:
                line += f"  ref {r.levels.entry_reference}  stop {r.levels.stop}  target {r.levels.target}"
            else:
                failed = [c.name for c in r.conditions if not c.passed]
                if failed:
                    line += f"  (failed: {', '.join(failed)})"
            self.stdout.write(line)
        self.stdout.write(f"Totals: {report.counts()}")
        self.stdout.write("Research output only; not investment advice.")
