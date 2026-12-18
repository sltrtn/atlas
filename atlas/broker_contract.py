"""Network-free broker contract harness for execution failure tests.

This module has no credentials, HTTP client, or live order route. Its simulated
broker is deliberately separate from the paper strategy ledger.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from .core import AtlasError, decimal


@dataclass(frozen=True)
class LimitOrder:
    client_order_id: str
    account_id: str
    instrument_id: str
    exchange: str
    side: str
    quantity: int
    limit_price: Decimal

    def __post_init__(self) -> None:
        for name in ("client_order_id", "account_id", "instrument_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value or len(value) > 128 or not value.isascii():
                raise AtlasError(f"broker order: invalid {name}")
        if self.exchange not in ("NSE", "BSE") or self.side not in ("BUY", "SELL"):
            raise AtlasError("broker order: unsupported exchange or side")
        if not isinstance(self.quantity, int) or isinstance(self.quantity, bool) or self.quantity <= 0:
            raise AtlasError("broker order: positive whole-share quantity required")
        price = decimal(self.limit_price, "limit_price", positive=True)
        object.__setattr__(self, "limit_price", price)


@dataclass(frozen=True)
class OrderView:
    client_order_id: str
    broker_order_id: str
    status: str
    quantity: int
    filled_quantity: int
    average_fill_price: Decimal | None

    def __post_init__(self) -> None:
        if self.status not in ("OPEN", "PARTIAL", "FILLED", "CANCELLED", "REJECTED"):
            raise AtlasError("broker view: unsupported status")
        if self.quantity <= 0 or not 0 <= self.filled_quantity <= self.quantity:
            raise AtlasError("broker view: invalid filled quantity")
        if (self.filled_quantity == 0) != (self.average_fill_price is None):
            raise AtlasError("broker view: inconsistent fill price")
        if ((self.status in ("OPEN", "REJECTED") and self.filled_quantity != 0)
                or (self.status == "PARTIAL" and not 0 < self.filled_quantity < self.quantity)
                or (self.status == "FILLED" and self.filled_quantity != self.quantity)):
            raise AtlasError("broker view: inconsistent status and quantity")
        if self.average_fill_price is not None:
            decimal(self.average_fill_price, "average_fill_price", positive=True)


class BrokerReadback(Protocol):
    """Minimum readback the future broker adapter must supply."""

    def get_order_by_client_id(self, client_order_id: str) -> OrderView | None: ...
    def list_orders(self) -> tuple[OrderView, ...]: ...
    def positions(self) -> dict[str, int]: ...
    def available_cash(self) -> Decimal: ...


class LostAcknowledgement(TimeoutError):
    """The broker may have accepted an order, so submission is uncertain."""


class SimulatedBroker:
    """Deterministic in-memory broker used only by contract tests."""

    def __init__(self, starting_cash: Decimal) -> None:
        self._cash = decimal(starting_cash, "starting_cash", nonnegative=True)
        self._orders: dict[str, LimitOrder] = {}
        self._views: dict[str, OrderView] = {}
        self._positions: dict[str, int] = {}

    def place(self, order: LimitOrder, *, lose_acknowledgement: bool = False) -> OrderView:
        existing = self._orders.get(order.client_order_id)
        if existing is not None:
            if existing != order:
                raise AtlasError("broker simulation: conflicting client order ID")
            return self._views[order.client_order_id]
        self._orders[order.client_order_id] = order
        view = OrderView(order.client_order_id, f"SIM-{len(self._orders)}", "OPEN", order.quantity, 0, None)
        self._views[order.client_order_id] = view
        if lose_acknowledgement:
            raise LostAcknowledgement("broker simulation: acknowledgement lost; query by client ID")
        return view

    def fill(self, client_order_id: str, quantity: int, price: Decimal) -> OrderView:
        order = self._orders.get(client_order_id)
        if order is None:
            raise AtlasError("broker simulation: unknown order")
        view = self._views[client_order_id]
        if view.status not in ("OPEN", "PARTIAL"):
            raise AtlasError("broker simulation: order cannot fill in current state")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
            raise AtlasError("broker simulation: invalid fill quantity")
        if quantity > view.quantity - view.filled_quantity:
            raise AtlasError("broker simulation: fill exceeds remaining quantity")
        fill_price = decimal(price, "fill_price", positive=True)
        if ((order.side == "BUY" and fill_price > order.limit_price)
                or (order.side == "SELL" and fill_price < order.limit_price)):
            raise AtlasError("broker simulation: fill violates limit price")
        notional = fill_price * quantity
        held = self._positions.get(order.instrument_id, 0)
        if order.side == "BUY" and notional > self._cash:
            raise AtlasError("broker simulation: insufficient cash")
        if order.side == "SELL" and quantity > held:
            raise AtlasError("broker simulation: insufficient shares")
        self._cash += -notional if order.side == "BUY" else notional
        self._positions[order.instrument_id] = held + quantity if order.side == "BUY" else held - quantity
        filled = view.filled_quantity + quantity
        prior_notional = (view.average_fill_price or Decimal(0)) * view.filled_quantity
        average = (prior_notional + notional) / filled
        next_status = "FILLED" if filled == view.quantity else "PARTIAL"
        updated = OrderView(view.client_order_id, view.broker_order_id, next_status,
                            view.quantity, filled, average)
        self._views[client_order_id] = updated
        return updated

    def cancel(self, client_order_id: str) -> OrderView:
        view = self._views.get(client_order_id)
        if view is None:
            raise AtlasError("broker simulation: unknown order")
        if view.status not in ("OPEN", "PARTIAL"):
            raise AtlasError("broker simulation: order cannot cancel in current state")
        updated = OrderView(view.client_order_id, view.broker_order_id, "CANCELLED",
                            view.quantity, view.filled_quantity, view.average_fill_price)
        self._views[client_order_id] = updated
        return updated

    def get_order_by_client_id(self, client_order_id: str) -> OrderView | None:
        return self._views.get(client_order_id)

    def list_orders(self) -> tuple[OrderView, ...]:
        return tuple(self._views.values())

    def positions(self) -> dict[str, int]:
        return dict(self._positions)

    def available_cash(self) -> Decimal:
        return self._cash
