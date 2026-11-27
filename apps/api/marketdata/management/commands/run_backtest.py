import json
from datetime import date
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from trademind_quant.backtest import BacktestConfig, run_backtest
from trademind_quant.calendar import CalendarCoverageError, load_nse_calendar
from trademind_quant.risk import RiskPolicy
from trademind_quant.strategies import REGISTRY, get_strategy

from marketdata.management.commands.run_scan import _parse_param
from marketdata.models import MarketDataSource
from marketdata.quant import historical_universe, load_history


class Command(BaseCommand):
    help = (
        "Backtest a strategy on stored daily candles with Indian delivery charges and slippage. "
        "Read-only and tenant-independent; use the API to save results. Research output, not advice."
    )

    def add_arguments(self, parser):
        parser.add_argument("--strategy", required=True, choices=sorted(REGISTRY))
        parser.add_argument("--start", required=True, type=date.fromisoformat)
        parser.add_argument("--end", required=True, type=date.fromisoformat)
        parser.add_argument("--capital", type=Decimal, default=Decimal("500000"))
        parser.add_argument("--risk-pct", type=Decimal, default=Decimal("1.0"))
        parser.add_argument("--min-turnover", type=Decimal, default=Decimal("10000000"))
        parser.add_argument("--horizon", type=int, default=10)
        parser.add_argument("--slippage-bps", type=Decimal, default=Decimal("10"))
        parser.add_argument("--source", default="fixture")
        parser.add_argument("--param", action="append", default=[])
        parser.add_argument("--json", action="store_true")

    def handle(self, *args, **o):
        try:
            strategy = get_strategy(o["strategy"], **dict(_parse_param(p) for p in o["param"]))
            policy = RiskPolicy(capital=o["capital"], risk_per_trade_pct=o["risk_pct"], min_avg_turnover=o["min_turnover"],
                                version="cli")
            config = BacktestConfig(o["start"], o["end"], o["horizon"], o["slippage_bps"])
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        source = MarketDataSource.objects.filter(code=o["source"]).first()
        if source is None:
            raise CommandError(f"No data source '{o['source']}'. Try: python manage.py load_fixture_data")

        from datetime import timedelta

        instruments = historical_universe(o["start"], o["end"])
        warmup = o["start"] - timedelta(days=int((strategy.required_bars() + 40) * 1.6) + 10)
        universe = {s: b for s, b in load_history(source, instruments, start=warmup, end=o["end"]).items() if b}
        try:
            result = run_backtest(universe, strategy, load_nse_calendar(), policy, config,
                                  ticks={i.symbol: i.tick_size for i in instruments}, data_source=source.code)
        except CalendarCoverageError as exc:
            raise CommandError(str(exc)) from None

        if o["json"]:
            self.stdout.write(json.dumps({"metrics": result.metrics, "manifest": result.manifest,
                                          "trades": result.trades}, indent=2, default=str))
            return
        m = result.metrics
        self.stdout.write(f"{strategy.name} v{strategy.version} [{strategy.config_hash}]  {o['start']} → {o['end']}"
                          + ("  (SYNTHETIC DATA)" if source.is_synthetic else ""))
        for key in ("end_equity", "total_return", "cagr", "sharpe", "max_drawdown", "avg_exposure", "trades",
                    "win_rate", "avg_r", "profit_factor", "total_charges_inr"):
            self.stdout.write(f"  {key:<20} {m.get(key)}")
        self.stdout.write(f"  data fingerprint     {result.manifest['data_fingerprint'][:16]}…")
        self.stdout.write("Past simulated results do not predict future returns. Research only; not advice.")
