"""Ejecución de órdenes.

- PaperBroker: simula con el precio real del momento (compra al ask, vende al
  bid) y cobra la comisión taker. Es conservador a propósito.
- LiveBroker: envía órdenes reales con ccxt. Primero intenta una orden límite
  "post-only" (comisión maker, más barata); si no se llena en unos minutos,
  completa a mercado. Los cierres de emergencia van directos a mercado.

Ninguno decide CUÁNDO operar: eso es del motor, después de la capa de riesgo.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .store import Store, now_iso

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Ticker:
    bid: float
    ask: float
    last: float

    @classmethod
    def from_ccxt(cls, t: dict) -> "Ticker":
        last = float(t.get("last") or t.get("close"))
        bid = float(t.get("bid") or last)
        ask = float(t.get("ask") or last)
        return cls(bid, ask, last)


@dataclass(frozen=True)
class Fill:
    ts: str
    side: str
    qty: float
    price: float
    fee: float
    reason: str
    order_id: str | None = None


class PaperBroker:
    mode = "paper"
    clock = staticmethod(now_iso)  # el motor lo sustituye por su propio reloj

    def __init__(self, store: Store, capital: float, fee_pct: float, slippage_pct: float):
        self.store, self.fee_pct, self.slippage_pct = store, fee_pct, slippage_pct
        if store.get("paper_cash") is None:
            store.set("paper_cash", capital)
            store.set("paper_qty", 0.0)

    def balances(self) -> tuple[float, float]:
        return float(self.store.get("paper_cash")), float(self.store.get("paper_qty"))

    def buy(self, usd: float, ticker: Ticker, reason: str) -> Fill | None:
        cash, qty = self.balances()
        usd = min(usd, cash)
        price = ticker.ask * (1 + self.slippage_pct)
        size = usd / (price * (1 + self.fee_pct))
        if size <= 0:
            return None
        fee = size * price * self.fee_pct
        self.store.set("paper_cash", cash - size * price - fee)
        self.store.set("paper_qty", qty + size)
        return self._record("buy", size, price, fee, reason)

    def sell_all(self, ticker: Ticker, reason: str, urgent: bool = False) -> Fill | None:
        cash, qty = self.balances()
        if qty <= 0:
            return None
        price = ticker.bid * (1 - self.slippage_pct)
        fee = qty * price * self.fee_pct
        self.store.set("paper_cash", cash + qty * price - fee)
        self.store.set("paper_qty", 0.0)
        return self._record("sell", qty, price, fee, reason)

    def _record(self, side, qty, price, fee, reason, order_id=None) -> Fill:
        fill = Fill(self.clock(), side, qty, price, fee, reason, order_id)
        self.store.add_fill(fill.ts, side, qty, price, fee, reason, self.mode, order_id)
        return fill


class LiveBroker:
    """Órdenes reales. Úsalo solo tras semanas de modo papel."""

    mode = "live"
    clock = staticmethod(now_iso)

    def __init__(self, exchange, symbol: str, store: Store, max_capital: float,
                 maker_wait_seconds: int = 60, maker_attempts: int = 3,
                 sleep=time.sleep):
        self.ex, self.symbol, self.store = exchange, symbol, store
        self.max_capital = max_capital
        self.maker_wait_seconds, self.maker_attempts = maker_wait_seconds, maker_attempts
        self.sleep = sleep
        self.ex.load_markets()
        market = self.ex.market(symbol)
        self.base, self.quote = market["base"], market["quote"]
        self.min_amount = float((market.get("limits", {}).get("amount", {}) or {}).get("min") or 0)

    def balances(self) -> tuple[float, float]:
        """Solo cuenta lo que es del bot: el BTC que el propio bot compró (nunca el
        que ya tenías en la cuenta) y el efectivo hasta el tope configurado."""
        bal = self.ex.fetch_balance()
        free_usd = float(bal.get("free", {}).get(self.quote) or 0)
        total_btc = float(bal.get("total", {}).get(self.base) or 0)
        bot_qty = min(float(self.store.get("live_qty", 0.0)), total_btc)
        used = bot_qty * float(self.store.get("entry_price") or 0)
        cash = max(0.0, min(free_usd, self.max_capital - used))
        return cash, bot_qty

    def buy(self, usd: float, ticker: Ticker, reason: str) -> Fill | None:
        cash, _ = self.balances()
        usd = min(usd, cash) * 0.99  # margen para la comisión
        amount = usd / ticker.ask
        return self._execute("buy", amount, reason, urgent=False)

    def sell_all(self, ticker: Ticker, reason: str, urgent: bool = False) -> Fill | None:
        _, qty = self.balances()
        return self._execute("sell", qty, reason, urgent=urgent)

    # --- interno ---
    def _amount(self, amount: float) -> float:
        return float(self.ex.amount_to_precision(self.symbol, amount))

    def _execute(self, side: str, amount: float, reason: str, urgent: bool) -> Fill | None:
        amount = self._amount(amount) if amount > 0 else 0.0
        if amount <= 0 or amount < self.min_amount:
            log.info("Orden %s descartada: cantidad %.8f bajo el mínimo", side, amount)
            return None
        filled = cost = fee = 0.0
        order_ids: list[str] = []
        remaining = amount

        if not urgent:
            for _ in range(self.maker_attempts):
                book = self.ex.fetch_order_book(self.symbol, 5)
                price = book["bids"][0][0] if side == "buy" else book["asks"][0][0]
                try:
                    order = self.ex.create_order(self.symbol, "limit", side, remaining,
                                                 self.ex.price_to_precision(self.symbol, price),
                                                 {"postOnly": True})
                except Exception as exc:  # p. ej. rechazada por cruzar el libro
                    log.warning("Orden límite rechazada: %s", exc)
                    continue
                order_ids.append(order["id"])
                self.sleep(self.maker_wait_seconds)
                order = self.ex.fetch_order(order["id"], self.symbol)
                if order.get("status") == "open":
                    try:
                        self.ex.cancel_order(order["id"], self.symbol)
                    except Exception as exc:  # pudo llenarse justo ahora
                        log.warning("Cancelación fallida: %s", exc)
                    order = self.ex.fetch_order(order["id"], self.symbol)
                f, c, fe = self._totals(order)
                filled, cost, fee = filled + f, cost + c, fee + fe
                remaining = self._amount(amount - filled)
                if remaining <= 0 or remaining < self.min_amount:
                    break

        if remaining > 0 and remaining >= self.min_amount:
            order = self.ex.create_order(self.symbol, "market", side, remaining)
            order_ids.append(order["id"])
            for _ in range(10):
                order = self.ex.fetch_order(order["id"], self.symbol)
                if order.get("status") in ("closed", "canceled"):
                    break
                self.sleep(2)
            f, c, fe = self._totals(order)
            filled, cost, fee = filled + f, cost + c, fee + fe

        if filled <= 0:
            return None
        owned = float(self.store.get("live_qty", 0.0))
        self.store.set("live_qty", owned + filled if side == "buy" else max(0.0, owned - filled))
        fill = Fill(self.clock(), side, filled, cost / filled, fee, reason, ",".join(order_ids))
        self.store.add_fill(fill.ts, side, filled, fill.price, fee, reason, self.mode, fill.order_id)
        return fill

    @staticmethod
    def _totals(order: dict) -> tuple[float, float, float]:
        filled = float(order.get("filled") or 0)
        cost = float(order.get("cost") or 0)
        if not cost and filled:
            cost = filled * float(order.get("average") or order.get("price") or 0)
        fee = float((order.get("fee") or {}).get("cost") or 0)
        return filled, cost, fee
