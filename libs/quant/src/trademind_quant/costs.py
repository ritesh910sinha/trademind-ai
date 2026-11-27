"""Indian equity-delivery trading charges and slippage.

Default rates: Groww equity delivery on NSE, verified 27 Nov 2026. Rates change; every
backtest manifest records the cost model version so results stay reproducible.
- Brokerage: lower of ₹20 or 0.1% of order value, minimum ₹5 (Groww help centre).
- STT (delivery): 0.1% on buy and sell.
- NSE transaction charge: ₹306.99 per crore each side + ₹0.01 IPFT (NSE/FA/73061, from 1 Mar 2026).
- SEBI turnover fee: ₹10 per crore.
- Stamp duty (delivery): 0.015% on buy only.
- DP charge: ₹20 per scrip on sell (₹0 below ₹100 debit value).
- GST: 18% on brokerage, exchange charges, IPFT, SEBI fee and DP charge (not on STT or stamp duty).
"""
from dataclasses import asdict, dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

D = Decimal
CRORE = D("10000000")
PAISE = D("0.01")


@dataclass(frozen=True)
class Charges:
    brokerage: Decimal
    stt: Decimal
    exchange: Decimal
    sebi: Decimal
    stamp: Decimal
    dp: Decimal
    gst: Decimal

    @property
    def total(self) -> Decimal:
        return self.brokerage + self.stt + self.exchange + self.sebi + self.stamp + self.dp + self.gst


@dataclass(frozen=True)
class CostModel:
    version: str = "groww-nse-delivery-2026-03"
    brokerage_pct: Decimal = D("0.1")
    brokerage_cap: Decimal = D("20")
    brokerage_min: Decimal = D("5")
    stt_pct: Decimal = D("0.1")
    exchange_per_crore: Decimal = D("307.00")  # 306.99 transaction charge + 0.01 IPFT
    sebi_per_crore: Decimal = D("10")
    stamp_buy_pct: Decimal = D("0.015")
    dp_per_sell: Decimal = D("20")
    dp_min_value: Decimal = D("100")
    gst_pct: Decimal = D("18")

    def _common(self, value: Decimal) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        brokerage = min(self.brokerage_cap, max(self.brokerage_min, value * self.brokerage_pct / 100))
        stt = value * self.stt_pct / 100
        exchange = value * self.exchange_per_crore / CRORE
        sebi = value * self.sebi_per_crore / CRORE
        return brokerage, stt, exchange, sebi

    def _round(self, *parts: Decimal) -> list[Decimal]:
        return [p.quantize(PAISE, rounding=ROUND_HALF_UP) for p in parts]

    def buy(self, price: Decimal, quantity: int) -> Charges:
        value = price * quantity
        brokerage, stt, exchange, sebi = self._common(value)
        stamp = value * self.stamp_buy_pct / 100
        gst = (brokerage + exchange + sebi) * self.gst_pct / 100
        b, s, e, sb, st, g = self._round(brokerage, stt, exchange, sebi, stamp, gst)
        return Charges(b, s, e, sb, st, D("0.00"), g)

    def sell(self, price: Decimal, quantity: int) -> Charges:
        value = price * quantity
        brokerage, stt, exchange, sebi = self._common(value)
        dp = self.dp_per_sell if value >= self.dp_min_value else D(0)
        gst = (brokerage + exchange + sebi + dp) * self.gst_pct / 100
        b, s, e, sb, d, g = self._round(brokerage, stt, exchange, sebi, dp, gst)
        return Charges(b, s, e, sb, D("0.00"), d, g)

    def describe(self) -> dict:
        return {k: str(v) for k, v in asdict(self).items()}


def apply_slippage(price: float | Decimal, bps: Decimal, *, buy: bool, tick: Decimal = D("0.05")) -> Decimal:
    """Worse fill by `bps` basis points, rounded to the tick against the trader."""
    p = D(str(price))
    adjusted = p * (1 + bps / 10000) if buy else p * (1 - bps / 10000)
    ticks = (adjusted / tick).to_integral_value(rounding=ROUND_CEILING if buy else ROUND_FLOOR)
    return (ticks * tick).quantize(tick)
