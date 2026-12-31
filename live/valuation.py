"""Translate quote-currency inputs once per tick before the existing risk checks."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from math import isfinite

from utils import get_logger

logger = get_logger("live")


class RiskValuation:
    def __init__(self, broker, account, fx):
        self.base = account.currency
        self.quote_currency = getattr(broker, "quote_currency", None)
        self.rates = dict(fx) if isinstance(fx, dict) else {}
        self.day = date.today().isoformat()

    def _convert(self, value, currency):
        if currency == self.base:
            return value
        pair = currency + self.base
        rate = self.rates.get(pair)
        if (self.base != "USD" or str(self.rates.get("as_of")) != self.day
                or not isinstance(rate, str)):
            raise ValueError(f"缺少当日直接汇率 {pair} ({self.day})")
        try:
            import pios_core
            if pios_core.API_VERSION != 1:
                raise ValueError("pios_core API 版本不兼容")
            amount = format(Decimal(str(value)), ".16f").rstrip("0").rstrip(".")
            return float(pios_core.usd_value(currency, amount, rate))
        except (ImportError, AttributeError, OSError) as exc:
            raise ValueError("跨币种交易需要 pios_core 0.28.0 或更高版本") from exc

    def positions(self, rows):
        result = {}
        for pos in rows:
            currency = getattr(pos, "currency", "") or self.base
            if currency != self.base:
                try:
                    market = self._convert(pos.market_value, currency)
                    pnl = self._convert(pos.unrealized_pnl, currency)
                except ValueError as exc:
                    # The global gate rejects unknown exposure. Keep quantities
                    # and original prices available for position closes.
                    logger.warning("持仓无法折算 %s: %s", pos.symbol, exc)
                    market = pnl = float("nan")
                pos = replace(pos, market_value=market, unrealized_pnl=pnl)
            result[pos.symbol] = pos
        return result

    def signals(self, signals, positions):
        result = []
        for signal in signals:
            sym = signal["symbol"]
            if signal["signal"] != 1 or sym in positions or not self.quote_currency:
                result.append(signal)
                continue
            currency = self.quote_currency(sym)
            if not currency:
                result.append(signal)
                continue
            try:
                quote = signal["price"]
                price = self._convert(quote, currency)
                atr = signal.get("atr")
                if atr is not None and isfinite(atr) and atr > 0:
                    atr = self._convert(atr, currency)
                result.append(dict(signal, price=price, atr=atr, _quote_price=quote, _currency=currency))
            except ValueError as exc:
                logger.warning("跳过无法折算的开仓信号 %s: %s", sym, exc)
        return result
