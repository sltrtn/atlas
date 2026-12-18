"""One-command synthetic risk-to-gateway demonstration and verifier."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sqlite3
from typing import Any

from .broker_contract import SimulatedBroker
from .core import AtlasError, canonical
from .data import load_snapshot
from .demo import run_demo, verify_demo
from .gateway import connect, dispatch, enqueue, reconcile, status
from .risk import AccountState, evaluate, load_policy


def run_gateway_demo(output: Path) -> dict[str, Any]:
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise AtlasError("gateway demo: output directory must be empty")
    output.mkdir(parents=True, exist_ok=True)
    fixture = run_demo(output / "paper_fixture")
    paper_report = json.loads((output / "paper_fixture" / "report.json").read_text())
    snapshot = load_snapshot(output / "paper_fixture" / "snapshots", paper_report["decision_snapshot_id"])
    policy = load_policy(output / "paper_fixture" / "paper_policy.json")
    broker = SimulatedBroker(policy.starting_cash)
    now = snapshot.bars[-1].available_at + timedelta(minutes=1)
    price = snapshot.bars[-1].close
    with closing(connect(output / "gateway.sqlite")) as con:
        queued = enqueue(con, broker, snapshot, policy, exchange="NSE", side="BUY", quantity=2,
                         limit_price=price, now=now, expiry_seconds=300)
        if queued["status"] != "QUEUED":
            raise AtlasError("gateway demo: expected a risk-approved queued intent")
        key = queued["intent_key"]
        uncertain = dispatch(con, broker, policy, key, now=now + timedelta(seconds=1),
                             lose_acknowledgement=True)
        opened = reconcile(con, broker, policy, key)
        broker.fill(key, 1, price)
        partial = reconcile(con, broker, policy, key)
        broker.fill(key, 1, price)
        filled = reconcile(con, broker, policy, key)
        account = status(con, policy.account_id)
    if [uncertain["status"], opened["status"], partial["status"], filled["status"]] != [
            "UNKNOWN", "OPEN", "PARTIAL", "FILLED"]:
        raise AtlasError("gateway demo: order lifecycle mismatch")
    report = {"kind": "synthetic_gateway_validation", "synthetic": True, "paper_only": True,
              "fixture_run_id": fixture["run_id"], "decision_snapshot_id": snapshot.snapshot_id,
              "policy_hash": policy.policy_hash, "queued": queued, "uncertain": uncertain,
              "opened": opened, "partial": partial, "filled": filled, "account": account,
              "limitations": ["in-memory simulated broker", "one synthetic instrument",
                              "no broker API, network orders, actual fees or investment-performance claim"]}
    (output / "gateway-report.json").write_bytes(canonical(report))
    return {"output": str(output.resolve()), "report": str((output / "gateway-report.json").resolve()),
            "intent_key": key, "status": filled["status"], "synthetic": True}


def verify_gateway_demo(output: Path) -> dict[str, Any]:
    try:
        report = json.loads((output / "gateway-report.json").read_text())
        if (report.get("kind") != "synthetic_gateway_validation" or report.get("synthetic") is not True
                or report.get("paper_only") is not True):
            raise AtlasError("gateway demo: wrong report type")
        fixture = verify_demo(output / "paper_fixture")
        if fixture["run_id"] != report["fixture_run_id"]:
            raise AtlasError("gateway demo: fixture run mismatch")
        snapshot = load_snapshot(output / "paper_fixture" / "snapshots", report["decision_snapshot_id"])
        policy = load_policy(output / "paper_fixture" / "paper_policy.json")
        if policy.policy_hash != report["policy_hash"] or not snapshot.manifest["source"]["synthetic"]:
            raise AtlasError("gateway demo: provenance mismatch")
        with closing(connect(output / "gateway.sqlite")) as con:
            account = status(con, policy.account_id)
            stored = con.execute("SELECT * FROM orders WHERE account_id=?", (policy.account_id,)).fetchone()
        if account != report["account"] or len(account["orders"]) != 1:
            raise AtlasError("gateway demo: ledger/report mismatch")
        order = account["orders"][0]
        key = order["intent_key"]
        initial_state = AccountState(policy.starting_cash, 0, policy.starting_cash,
                                     policy.starting_cash, False, False)
        verdict = evaluate(policy, initial_state, snapshot.bars[-1], side="BUY", quantity=2,
                           now=datetime.fromisoformat(stored["decision_at"]),
                           intent_key=key, synthetic=True, calendar_verified=False)
        if (verdict.status != "PASS" or stored["intent_hash"] != verdict.intent_hash
                or report["queued"].get("risk") != verdict.as_dict()):
            raise AtlasError("gateway demo: risk approval mismatch")
        if (order["status"] != "FILLED" or order["side"] != "BUY" or order["quantity"] != 2
                or order["filled_quantity"] != 2 or order["snapshot_id"] != snapshot.snapshot_id
                or Decimal(order["limit_price"]) != snapshot.bars[-1].close
                or Decimal(order["average_fill_price"]) != snapshot.bars[-1].close
                or account["shares"] != 2
                or Decimal(account["cash"]) != policy.starting_cash - 2 * snapshot.bars[-1].close):
            raise AtlasError("gateway demo: broker accounting mismatch")
        expected = ("queued", "uncertain", "opened", "partial", "filled")
        statuses = ("QUEUED", "UNKNOWN", "OPEN", "PARTIAL", "FILLED")
        if any(report[name].get("intent_key") != key or report[name].get("status") != state
               for name, state in zip(expected, statuses)):
            raise AtlasError("gateway demo: lifecycle report mismatch")
        if (report["opened"].get("filled_quantity") != 0
                or report["partial"].get("filled_quantity") != 1
                or report["filled"].get("filled_quantity") != 2):
            raise AtlasError("gateway demo: fill progression mismatch")
        return {"verified": True, "synthetic": True, "intent_key": key,
                "checks": ["fixture_verification", "snapshot_lineage", "audit_chain",
                           "ledger_report_match", "broker_accounting", "order_lifecycle"]}
    except (OSError, json.JSONDecodeError, KeyError, IndexError, TypeError, InvalidOperation,
            sqlite3.DatabaseError) as exc:
        raise AtlasError("gateway demo: missing or malformed artifact") from exc
