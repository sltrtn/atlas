"""Durable simulated gateway failure and recovery tests."""

from __future__ import annotations

from contextlib import closing
from datetime import timedelta
from decimal import Decimal
import json
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from atlas.broker_contract import LimitOrder, SimulatedBroker
from atlas.core import AtlasError
from atlas.data import load_snapshot
from atlas.demo import run_demo
from atlas.gateway import backup, connect, dispatch, enqueue, reconcile, status, stop
from atlas.risk import load_policy


class GatewayTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "fixture"
        run_demo(self.output)
        report = json.loads((self.output / "report.json").read_text())
        self.snapshot = load_snapshot(self.output / "snapshots", report["decision_snapshot_id"])
        self.policy = load_policy(self.output / "paper_policy.json")
        self.db = self.root / "gateway.sqlite"
        self.broker = SimulatedBroker(self.policy.starting_cash)
        self.now = self.snapshot.bars[-1].available_at + timedelta(minutes=1)

    def queue(self, con: sqlite3.Connection, *, now=None, quantity=2):
        return enqueue(con, self.broker, self.snapshot, self.policy, exchange="NSE", side="BUY",
                       quantity=quantity, limit_price=self.snapshot.bars[-1].close,
                       now=now or self.now, expiry_seconds=300)

    def test_lost_ack_partial_fill_restart_and_reconciliation(self) -> None:
        with closing(connect(self.db)) as con:
            queued = self.queue(con)
            self.assertEqual(queued["status"], "QUEUED")
            key = queued["intent_key"]
            self.assertEqual(self.queue(con)["duplicate"], True)
            self.assertEqual(dispatch(con, self.broker, self.policy, key,
                                      now=self.now + timedelta(seconds=1), lose_acknowledgement=True)["status"], "UNKNOWN")
            self.assertEqual(dispatch(con, self.broker, self.policy, key,
                                      now=self.now + timedelta(seconds=2))["status"], "UNKNOWN")
            self.assertEqual(len(self.broker.list_orders()), 1)
        with closing(connect(self.db)) as con:
            self.assertEqual(reconcile(con, self.broker, self.policy, key)["status"], "OPEN")
            price = self.snapshot.bars[-1].close
            self.broker.fill(key, 1, price)
            self.assertEqual(reconcile(con, self.broker, self.policy, key)["status"], "PARTIAL")
            self.broker.fill(key, 1, price)
            self.assertEqual(reconcile(con, self.broker, self.policy, key)["status"], "FILLED")
            account = status(con, self.policy.account_id)
            self.assertEqual(account["shares"], 2)
            self.assertEqual(Decimal(account["cash"]), self.policy.starting_cash - 2 * price)
            self.assertEqual(account["orders"][0]["filled_quantity"], 2)
            self.assertFalse(account["stopped"])
            self.assertEqual(self.queue(con, quantity=1)["reasons"], ["SESSION_ALREADY_ORDERED"])
            account = status(con, self.policy.account_id)
            backup(con, self.root / "gateway-backup.sqlite")
        with closing(connect(self.db)) as con:
            self.assertEqual(status(con, self.policy.account_id), account)
        with closing(connect(self.root / "gateway-backup.sqlite")) as con:
            self.assertEqual(status(con, self.policy.account_id), account)

    def test_expiry_stop_stale_and_broker_desync_fail_closed(self) -> None:
        with closing(connect(self.db)) as con:
            stale = self.queue(con, now=self.now + timedelta(hours=2))
            self.assertEqual(stale["status"], "ABSTAIN")
            queued = self.queue(con)
            key = queued["intent_key"]
            expired = dispatch(con, self.broker, self.policy, key, now=self.now + timedelta(seconds=301))
            self.assertEqual(expired["status"], "REJECTED")
            self.assertEqual(self.broker.list_orders(), ())
        with closing(connect(self.root / "stopped.sqlite")) as con:
            stop(con, self.policy)
            self.assertEqual(self.queue(con)["status"], "REJECT")
            self.assertEqual(self.broker.list_orders(), ())
        with closing(connect(self.root / "desync.sqlite")) as con:
            self.broker = SimulatedBroker(self.policy.starting_cash + Decimal(1))
            self.assertEqual(self.queue(con)["reasons"], ["BROKER_DESYNC"])
            self.assertTrue(status(con, self.policy.account_id)["stopped"])

    def test_crash_after_submit_and_unknown_without_readback(self) -> None:
        with closing(connect(self.db)) as con:
            key = self.queue(con)["intent_key"]
            self.assertEqual(reconcile(con, self.broker, self.policy, key)["status"], "QUEUED")
            con.execute("UPDATE orders SET status='SUBMITTING' WHERE intent_key=?", (key,))
            # Emulate a process crash after the broker accepted the order but before local ack persisted.
            self.broker.place(LimitOrder(key, self.policy.account_id, self.policy.instrument_id,
                                         "NSE", "BUY", 2, self.snapshot.bars[-1].close))
        with closing(connect(self.db)) as con:
            self.assertEqual(reconcile(con, self.broker, self.policy, key)["status"], "OPEN")
            self.assertEqual(len(self.broker.list_orders()), 1)
        with closing(connect(self.root / "unknown.sqlite")) as con:
            self.broker = SimulatedBroker(self.policy.starting_cash)
            key = self.queue(con)["intent_key"]
            con.execute("UPDATE orders SET status='SUBMITTING' WHERE intent_key=?", (key,))
            self.assertEqual(reconcile(con, self.broker, self.policy, key)["status"], "UNKNOWN")
            self.assertEqual(dispatch(con, self.broker, self.policy, key, now=self.now)["status"], "UNKNOWN")
            self.assertEqual(self.broker.list_orders(), ())

    def test_unexpected_position_on_readback_stops_gateway(self) -> None:
        with closing(connect(self.db)) as con:
            key = self.queue(con)["intent_key"]
            self.assertEqual(dispatch(con, self.broker, self.policy, key, now=self.now)["status"], "OPEN")
            self.broker._positions["UNEXPECTED"] = 1  # fault injection: manual or unrelated broker activity
            self.assertEqual(reconcile(con, self.broker, self.policy, key)["reasons"], ["BROKER_DESYNC"])
            self.assertTrue(status(con, self.policy.account_id)["stopped"])

    def test_unexpected_broker_view_cannot_advance_queued_intent(self) -> None:
        with closing(connect(self.db)) as con:
            key = self.queue(con)["intent_key"]
            self.broker.place(LimitOrder(key, self.policy.account_id, self.policy.instrument_id,
                                         "NSE", "BUY", 2, self.snapshot.bars[-1].close))
            self.assertEqual(reconcile(con, self.broker, self.policy, key)["reasons"], ["BROKER_DESYNC"])
            self.assertEqual(status(con, self.policy.account_id)["orders"][0]["status"], "QUEUED")
            self.assertTrue(status(con, self.policy.account_id)["stopped"])

    def test_audit_tamper_and_schema_rejected(self) -> None:
        with closing(connect(self.db)) as con:
            self.queue(con)
            con.execute("UPDATE events SET payload='{}' WHERE id=1")
        with self.assertRaisesRegex(AtlasError, "audit chain"):
            connect(self.db)
        other = self.root / "future.sqlite"
        with closing(sqlite3.connect(other)) as con:
            con.execute("PRAGMA user_version=99")
        with self.assertRaisesRegex(AtlasError, "schema"):
            connect(other)

    def test_public_gateway_demo_and_verifier(self) -> None:
        root = Path(__file__).resolve().parents[1]
        output = self.root / "gateway-demo"
        run = subprocess.run([sys.executable, "-m", "atlas", "gateway-demo", "--output", str(output)],
                             cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["status"], "FILLED")
        verify = subprocess.run([sys.executable, "-m", "atlas", "verify-gateway-demo", "--output", str(output)],
                                cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(verify.returncode, 0, verify.stderr)
        self.assertTrue(json.loads(verify.stdout)["verified"])
        report_path = output / "gateway-report.json"
        report = json.loads(report_path.read_text())
        report["account"]["cash"] = "999999"
        report_path.write_text(json.dumps(report))
        tampered = subprocess.run([sys.executable, "-m", "atlas", "verify-gateway-demo", "--output", str(output)],
                                  cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(tampered.returncode, 2)


if __name__ == "__main__":
    unittest.main()
