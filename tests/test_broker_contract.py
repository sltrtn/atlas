"""Broker-facing failure semantics without a network or real account."""

from __future__ import annotations

from decimal import Decimal
import unittest

from atlas.broker_contract import LimitOrder, LostAcknowledgement, SimulatedBroker
from atlas.core import AtlasError


class BrokerContractTest(unittest.TestCase):
    def test_lost_acknowledgement_requires_readback_and_duplicate_is_safe(self) -> None:
        broker = SimulatedBroker(Decimal("1000"))
        order = LimitOrder("intent-1", "account-1", "SYNTH_EQ", "NSE", "BUY", 4, Decimal("100"))
        with self.assertRaises(LostAcknowledgement):
            broker.place(order, lose_acknowledgement=True)
        observed = broker.get_order_by_client_id(order.client_order_id)
        self.assertIsNotNone(observed)
        self.assertEqual(observed.status, "OPEN")
        self.assertEqual(broker.place(order), observed)
        self.assertEqual(len(broker.list_orders()), 1)
        with self.assertRaisesRegex(AtlasError, "conflicting"):
            broker.place(LimitOrder("intent-1", "account-1", "SYNTH_EQ", "NSE", "BUY", 5, Decimal("100")))

    def test_partial_fill_cancel_and_account_readback(self) -> None:
        broker = SimulatedBroker(Decimal("1000"))
        order = LimitOrder("intent-2", "account-1", "SYNTH_EQ", "BSE", "BUY", 4, Decimal("100"))
        broker.place(order)
        partial = broker.fill(order.client_order_id, 2, Decimal("99"))
        self.assertEqual((partial.status, partial.filled_quantity, partial.average_fill_price),
                         ("PARTIAL", 2, Decimal("99")))
        self.assertEqual(broker.available_cash(), Decimal("802"))
        self.assertEqual(broker.positions(), {"SYNTH_EQ": 2})
        self.assertEqual(broker.cancel(order.client_order_id).status, "CANCELLED")
        with self.assertRaisesRegex(AtlasError, "cannot fill"):
            broker.fill(order.client_order_id, 1, Decimal("100"))
        sell = LimitOrder("intent-3", "account-1", "SYNTH_EQ", "BSE", "SELL", 2, Decimal("101"))
        broker.place(sell)
        self.assertEqual(broker.fill(sell.client_order_id, 2, Decimal("101")).status, "FILLED")
        self.assertEqual(broker.positions(), {"SYNTH_EQ": 0})
        self.assertEqual(broker.available_cash(), Decimal("1004"))

    def test_invalid_order_and_overspend_rejected(self) -> None:
        with self.assertRaisesRegex(AtlasError, "exchange"):
            LimitOrder("intent", "account", "SYNTH_EQ", "UNKNOWN", "BUY", 1, Decimal("100"))
        with self.assertRaisesRegex(AtlasError, "quantity"):
            LimitOrder("intent", "account", "SYNTH_EQ", "NSE", "BUY", 0, Decimal("100"))
        broker = SimulatedBroker(Decimal("50"))
        order = LimitOrder("intent", "account", "SYNTH_EQ", "NSE", "BUY", 1, Decimal("100"))
        broker.place(order)
        with self.assertRaisesRegex(AtlasError, "cash"):
            broker.fill(order.client_order_id, 1, Decimal("100"))
        self.assertEqual(broker.available_cash(), Decimal("50"))
        self.assertEqual(broker.positions(), {})


if __name__ == "__main__":
    unittest.main()
