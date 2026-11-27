"""Run one strategy over a universe at a point in time, with explicit data-quality gates.

Every symbol ends in exactly one outcome: a strategy result, or a skip with a reason. Nothing
is silently dropped, and nothing after `as_of` is visible to the strategy.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .bars import Bar, bars_as_of, missing_sessions, validate_bars
from .calendar import CalendarCoverageError, NSECalendar
from .strategies.base import CANDIDATE, Strategy, StrategyResult, describe

SKIP_INVALID = "invalid_data"
SKIP_NO_DATA = "no_data"
SKIP_STALE = "stale_data"
SKIP_GAPS = "missing_sessions"
SKIP_CALENDAR = "calendar_coverage"


@dataclass(frozen=True)
class SymbolOutcome:
    symbol: str
    result: StrategyResult | None = None
    skip_reason: str | None = None
    detail: str = ""
    last_session: date | None = None


@dataclass
class ScanReport:
    as_of: datetime
    expected_session: date
    strategy: dict[str, Any]
    calendar_version: str
    outcomes: list[SymbolOutcome] = field(default_factory=list)

    @property
    def candidates(self) -> list[SymbolOutcome]:
        return [o for o in self.outcomes if o.result is not None and o.result.status == CANDIDATE]

    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for o in self.outcomes:
            key = o.result.status if o.result else f"skipped:{o.skip_reason}"
            counts[key] = counts.get(key, 0) + 1
        return dict(sorted(counts.items()))


def scan(
    universe: Mapping[str, Sequence[Bar]],
    strategy: Strategy,
    as_of: datetime,
    calendar: NSECalendar,
    *,
    ticks: Mapping[str, Decimal] | None = None,
    max_stale_sessions: int = 0,
    max_missing_sessions: int = 0,
) -> ScanReport:
    expected = calendar.latest_closed_session(as_of)
    report = ScanReport(as_of, expected.session_date, describe(strategy, as_of), calendar.version)
    window = strategy.required_bars()

    for symbol in sorted(universe):
        visible = bars_as_of(universe[symbol], as_of)
        if not visible:
            report.outcomes.append(SymbolOutcome(symbol, skip_reason=SKIP_NO_DATA, detail="no bars closed by as_of"))
            continue
        last = visible[-1].session_date

        quality = validate_bars(visible)
        if not quality.ok:
            report.outcomes.append(SymbolOutcome(symbol, skip_reason=SKIP_INVALID, detail="; ".join(quality.errors[:3]), last_session=last))
            continue

        try:
            if last < expected.session_date:
                behind = len(calendar.sessions(last, expected.session_date)) - 1
                if behind > max_stale_sessions:
                    report.outcomes.append(SymbolOutcome(
                        symbol, skip_reason=SKIP_STALE,
                        detail=f"last bar {last}, expected {expected.session_date} ({behind} sessions behind)",
                        last_session=last,
                    ))
                    continue
            recent = visible[-window:]
            gaps = missing_sessions(recent, calendar)
        except CalendarCoverageError as exc:
            report.outcomes.append(SymbolOutcome(symbol, skip_reason=SKIP_CALENDAR, detail=str(exc), last_session=last))
            continue
        if len(gaps) > max_missing_sessions:
            shown = ", ".join(str(d) for d in gaps[:3])
            report.outcomes.append(SymbolOutcome(
                symbol, skip_reason=SKIP_GAPS, detail=f"{len(gaps)} missing sessions in lookback (e.g. {shown})", last_session=last,
            ))
            continue

        tick = (ticks or {}).get(symbol, Decimal("0.05"))
        report.outcomes.append(SymbolOutcome(symbol, result=strategy.evaluate(visible, tick=tick), last_session=last))

    return report
