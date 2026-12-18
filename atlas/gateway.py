"""Durable simulated order gateway; no network or live broker capability.

The gateway accepts only the in-memory SimulatedBroker and synthetic snapshots.
It deliberately cannot be configured with an HTTP endpoint or credential.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from typing import Any

from .broker_contract import LimitOrder, LostAcknowledgement, OrderView, SimulatedBroker
from .core import AtlasError, bar_from_dict, canonical, decimal, digest
from .data import Snapshot
from .risk import AccountState, Policy, evaluate

TERMINAL = ("FILLED", "CANCELLED", "REJECTED")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    version = con.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, 1):
        con.close()
        raise AtlasError("gateway: unsupported schema version")
    if version == 0 and con.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
        con.close()
        raise AtlasError("gateway: unversioned database requires migration")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS accounts (
      account_id TEXT PRIMARY KEY, policy_hash TEXT NOT NULL,
      cash TEXT NOT NULL, shares INTEGER NOT NULL CHECK(shares>=0),
      day_start_equity TEXT NOT NULL, peak_equity TEXT NOT NULL,
      stopped INTEGER NOT NULL CHECK(stopped IN (0,1)), last_session TEXT
    );
    CREATE TABLE IF NOT EXISTS orders (
      intent_key TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(account_id),
      policy_hash TEXT NOT NULL, strategy_version TEXT NOT NULL,
      snapshot_id TEXT NOT NULL, bar_json TEXT NOT NULL, intent_hash TEXT NOT NULL,
      decision_session TEXT NOT NULL,
      exchange TEXT NOT NULL, side TEXT NOT NULL, quantity INTEGER NOT NULL,
      limit_price TEXT NOT NULL, decision_at TEXT NOT NULL, expires_at TEXT NOT NULL,
      status TEXT NOT NULL, broker_order_id TEXT,
      filled_quantity INTEGER NOT NULL DEFAULT 0, average_fill_price TEXT,
      UNIQUE(account_id,strategy_version,decision_session)
    );
    CREATE TABLE IF NOT EXISTS events (
      id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
      kind TEXT NOT NULL, event_at TEXT NOT NULL, payload TEXT NOT NULL,
      previous_hash TEXT NOT NULL, event_hash TEXT NOT NULL
    );
    """)
    if version == 0:
        con.execute("PRAGMA user_version=1")
    try:
        verify_audit(con)
    except Exception:
        con.close()
        raise
    return con


def verify_audit(con: sqlite3.Connection) -> None:
    previous = "0" * 64
    for row in con.execute("SELECT account_id,kind,event_at,payload,previous_hash,event_hash FROM events ORDER BY id"):
        try:
            payload = json.loads(row["payload"])
        except json.JSONDecodeError as exc:
            raise AtlasError("gateway: malformed audit event") from exc
        body = {"account_id": row["account_id"], "kind": row["kind"], "event_at": row["event_at"],
                "payload": payload, "previous_hash": previous}
        if row["previous_hash"] != previous or row["event_hash"] != digest(canonical(body)):
            raise AtlasError("gateway: audit chain mismatch")
        previous = row["event_hash"]


def _event(con: sqlite3.Connection, account_id: str, kind: str, payload: dict[str, Any]) -> None:
    prior = con.execute("SELECT event_hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
    previous = prior[0] if prior else "0" * 64
    event_at = datetime.now(timezone.utc).isoformat()
    body = {"account_id": account_id, "kind": kind, "event_at": event_at,
            "payload": payload, "previous_hash": previous}
    con.execute("INSERT INTO events(account_id,kind,event_at,payload,previous_hash,event_hash) VALUES(?,?,?,?,?,?)",
                (account_id, kind, event_at, canonical(payload).decode(), previous, digest(canonical(body))))


def _account(con: sqlite3.Connection, policy: Policy) -> sqlite3.Row:
    row = con.execute("SELECT * FROM accounts WHERE account_id=?", (policy.account_id,)).fetchone()
    if row is None:
        con.execute("INSERT INTO accounts VALUES(?,?,?,?,?,?,?,?)",
                    (policy.account_id, policy.policy_hash, str(policy.starting_cash), 0,
                     str(policy.starting_cash), str(policy.starting_cash), 0, None))
        _event(con, policy.account_id, "ACCOUNT_OPENED", {"policy_hash": policy.policy_hash})
        row = con.execute("SELECT * FROM accounts WHERE account_id=?", (policy.account_id,)).fetchone()
    if row["policy_hash"] != policy.policy_hash:
        raise AtlasError("gateway: policy changed; controlled migration required")
    return row


def _readback_matches(account: sqlite3.Row, broker: SimulatedBroker, instrument_id: str) -> bool:
    positions = broker.positions()
    return (Decimal(account["cash"]) == broker.available_cash()
            and account["shares"] == positions.get(instrument_id, 0)
            and all(quantity == 0 for key, quantity in positions.items() if key != instrument_id))


def _guard_snapshot(snapshot: Snapshot, policy: Policy) -> None:
    source = snapshot.manifest["source"]
    if source["synthetic"] is not True or source["instrument_id"] != policy.instrument_id:
        raise AtlasError("gateway: only matching synthetic snapshots are supported")


def enqueue(con: sqlite3.Connection, broker: SimulatedBroker, snapshot: Snapshot, policy: Policy, *,
            exchange: str, side: str, quantity: int, limit_price: Decimal,
            now: datetime, expiry_seconds: int) -> dict[str, Any]:
    """Risk-check a synthetic proposal and persist it before any dispatch."""
    _guard_snapshot(snapshot, policy)
    if now.tzinfo is None or not isinstance(expiry_seconds, int) or isinstance(expiry_seconds, bool) or not 1 <= expiry_seconds <= 3600:
        raise AtlasError("gateway: valid decision time and expiry required")
    now = now.astimezone(timezone.utc)
    bar = snapshot.bars[-1]
    price = decimal(limit_price, "limit_price", positive=True)
    if price != bar.close:
        raise AtlasError("gateway: simulation limit must equal decision close")
    key = digest(canonical({"account": policy.account_id, "strategy": policy.strategy_version,
                            "session": bar.session, "exchange": exchange, "side": side,
                            "quantity": quantity, "limit_price": str(price)}))
    LimitOrder(key, policy.account_id, policy.instrument_id, exchange, side, quantity, price)
    con.execute("BEGIN IMMEDIATE")
    try:
        account = _account(con, policy)
        prior = con.execute("SELECT status FROM orders WHERE intent_key=?", (key,)).fetchone()
        if prior:
            con.execute("COMMIT")
            return {"intent_key": key, "status": prior["status"], "duplicate": True}
        same_session = con.execute("SELECT 1 FROM orders WHERE account_id=? AND strategy_version=? AND decision_session=?",
                                   (policy.account_id, policy.strategy_version, bar.session)).fetchone()
        if same_session:
            _event(con, policy.account_id, "SESSION_DUPLICATE_REJECTED", {"session": bar.session})
            con.execute("COMMIT")
            return {"status": "REJECT", "reasons": ["SESSION_ALREADY_ORDERED"]}
        if not _readback_matches(account, broker, policy.instrument_id):
            con.execute("UPDATE accounts SET stopped=1 WHERE account_id=?", (policy.account_id,))
            _event(con, policy.account_id, "BROKER_DESYNC", {"stage": "enqueue"})
            con.execute("COMMIT")
            return {"status": "ABSTAIN", "reasons": ["BROKER_DESYNC"]}
        pending = con.execute("SELECT 1 FROM orders WHERE account_id=? AND status NOT IN ('FILLED','CANCELLED','REJECTED') LIMIT 1",
                              (policy.account_id,)).fetchone()
        state = AccountState(Decimal(account["cash"]), account["shares"],
                             Decimal(account["day_start_equity"]), Decimal(account["peak_equity"]),
                             bool(account["stopped"]), pending is not None)
        verdict = evaluate(policy, state, bar, side=side, quantity=quantity, now=now,
                           intent_key=key, synthetic=True, calendar_verified=False)
        _event(con, policy.account_id, "RISK_VERDICT", {"intent_key": key, **verdict.as_dict()})
        if verdict.status != "PASS":
            con.execute("COMMIT")
            return {"status": verdict.status, "reasons": list(verdict.reasons), "intent_key": key}
        expires = now + timedelta(seconds=expiry_seconds)
        con.execute("""INSERT INTO orders(intent_key,account_id,policy_hash,strategy_version,snapshot_id,
                     bar_json,intent_hash,decision_session,exchange,side,quantity,limit_price,decision_at,expires_at,status)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'QUEUED')""",
                    (key, policy.account_id, policy.policy_hash, policy.strategy_version, snapshot.snapshot_id,
                     canonical(bar.as_dict()).decode(), verdict.intent_hash, bar.session, exchange, side, quantity,
                     str(price), now.isoformat(), expires.isoformat()))
        _event(con, policy.account_id, "ORDER_QUEUED", {"intent_key": key, "snapshot_id": snapshot.snapshot_id,
                                                        "policy_hash": policy.policy_hash})
        con.execute("COMMIT")
        return {"intent_key": key, "status": "QUEUED", "risk": verdict.as_dict()}
    except Exception:
        con.execute("ROLLBACK")
        raise


def dispatch(con: sqlite3.Connection, broker: SimulatedBroker, policy: Policy, intent_key: str, *,
             now: datetime, lose_acknowledgement: bool = False) -> dict[str, Any]:
    """Persist SUBMITTING first; never resubmit a possibly accepted order."""
    if now.tzinfo is None:
        raise AtlasError("gateway: timezone-aware dispatch required")
    now = now.astimezone(timezone.utc)
    con.execute("BEGIN IMMEDIATE")
    try:
        account = _account(con, policy)
        order = con.execute("SELECT * FROM orders WHERE intent_key=? AND account_id=?",
                            (intent_key, policy.account_id)).fetchone()
        if order is None:
            raise AtlasError("gateway: unknown intent")
        if order["status"] != "QUEUED":
            con.execute("COMMIT")
            return {"intent_key": intent_key, "status": order["status"], "duplicate": True}
        if not _readback_matches(account, broker, policy.instrument_id):
            con.execute("UPDATE accounts SET stopped=1 WHERE account_id=?", (policy.account_id,))
            _event(con, policy.account_id, "BROKER_DESYNC", {"stage": "dispatch", "intent_key": intent_key})
            con.execute("COMMIT")
            return {"intent_key": intent_key, "status": "ABSTAIN", "reasons": ["BROKER_DESYNC"]}
        bar = bar_from_dict(json.loads(order["bar_json"]))
        other = con.execute("SELECT 1 FROM orders WHERE account_id=? AND intent_key<>? AND status NOT IN ('FILLED','CANCELLED','REJECTED') LIMIT 1",
                            (policy.account_id, intent_key)).fetchone()
        state = AccountState(Decimal(account["cash"]), account["shares"],
                             Decimal(account["day_start_equity"]), Decimal(account["peak_equity"]),
                             bool(account["stopped"]), other is not None)
        verdict = evaluate(policy, state, bar, side=order["side"], quantity=order["quantity"],
                           now=now, intent_key=intent_key, synthetic=True, calendar_verified=False)
        if (now > datetime.fromisoformat(order["expires_at"]) or verdict.status != "PASS"
                or verdict.intent_hash != order["intent_hash"] or verdict.policy_hash != order["policy_hash"]):
            con.execute("UPDATE orders SET status='REJECTED' WHERE intent_key=?", (intent_key,))
            _event(con, policy.account_id, "DISPATCH_REJECTED", {"intent_key": intent_key,
                                                                 "reasons": list(verdict.reasons) + (["EXPIRED"] if now > datetime.fromisoformat(order["expires_at"]) else [])})
            con.execute("COMMIT")
            return {"intent_key": intent_key, "status": "REJECTED"}
        con.execute("UPDATE orders SET status='SUBMITTING' WHERE intent_key=?", (intent_key,))
        _event(con, policy.account_id, "SUBMITTING", {"intent_key": intent_key})
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    request = LimitOrder(intent_key, policy.account_id, policy.instrument_id, order["exchange"],
                         order["side"], order["quantity"], Decimal(order["limit_price"]))
    try:
        view = broker.place(request, lose_acknowledgement=lose_acknowledgement)
    except LostAcknowledgement:
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("UPDATE orders SET status='UNKNOWN' WHERE intent_key=? AND status='SUBMITTING'", (intent_key,))
            _event(con, policy.account_id, "ACK_LOST", {"intent_key": intent_key})
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        return {"intent_key": intent_key, "status": "UNKNOWN"}
    return _apply_view(con, broker, policy, intent_key, view)


def _apply_view(con: sqlite3.Connection, broker: SimulatedBroker, policy: Policy,
                intent_key: str, view: OrderView) -> dict[str, Any]:
    con.execute("BEGIN IMMEDIATE")
    try:
        account = _account(con, policy)
        order = con.execute("SELECT * FROM orders WHERE intent_key=? AND account_id=?",
                            (intent_key, policy.account_id)).fetchone()
        if order is None:
            raise AtlasError("gateway: unknown intent")
        if order["status"] == "QUEUED":
            con.execute("UPDATE accounts SET stopped=1 WHERE account_id=?", (policy.account_id,))
            _event(con, policy.account_id, "BROKER_DESYNC", {"stage": "queued_readback", "intent_key": intent_key})
            con.execute("COMMIT")
            return {"intent_key": intent_key, "status": "ABSTAIN", "reasons": ["BROKER_DESYNC"]}
        if view.client_order_id != intent_key or view.quantity != order["quantity"]:
            raise AtlasError("gateway: broker identity or quantity mismatch")
        if order["broker_order_id"] and order["broker_order_id"] != view.broker_order_id:
            raise AtlasError("gateway: broker order ID changed")
        old_filled = order["filled_quantity"]
        if view.filled_quantity < old_filled or (order["status"] in TERMINAL and
                                                (view.status != order["status"] or view.filled_quantity != old_filled)):
            raise AtlasError("gateway: regressed broker state")
        old_notional = Decimal(order["average_fill_price"] or "0") * old_filled
        new_notional = (view.average_fill_price or Decimal(0)) * view.filled_quantity
        delta_notional = new_notional - old_notional
        delta_shares = view.filled_quantity - old_filled
        cash = Decimal(account["cash"]) + (-delta_notional if order["side"] == "BUY" else delta_notional)
        shares = account["shares"] + (delta_shares if order["side"] == "BUY" else -delta_shares)
        positions = broker.positions()
        if (cash != broker.available_cash() or shares != positions.get(policy.instrument_id, 0)
                or any(quantity != 0 for key, quantity in positions.items() if key != policy.instrument_id)):
            con.execute("UPDATE accounts SET stopped=1 WHERE account_id=?", (policy.account_id,))
            _event(con, policy.account_id, "BROKER_DESYNC", {"stage": "reconcile", "intent_key": intent_key})
            con.execute("COMMIT")
            return {"intent_key": intent_key, "status": "ABSTAIN", "reasons": ["BROKER_DESYNC"]}
        con.execute("UPDATE accounts SET cash=?,shares=? WHERE account_id=?",
                    (str(cash), shares, policy.account_id))
        con.execute("""UPDATE orders SET status=?,broker_order_id=?,filled_quantity=?,average_fill_price=?
                     WHERE intent_key=?""",
                    (view.status, view.broker_order_id, view.filled_quantity,
                     str(view.average_fill_price) if view.average_fill_price is not None else None, intent_key))
        _event(con, policy.account_id, "BROKER_STATE", {"intent_key": intent_key, "status": view.status,
                                                        "filled_quantity": view.filled_quantity,
                                                        "broker_order_id": view.broker_order_id})
        con.execute("COMMIT")
        return {"intent_key": intent_key, "status": view.status, "filled_quantity": view.filled_quantity,
                "broker_order_id": view.broker_order_id}
    except Exception:
        con.execute("ROLLBACK")
        raise


def reconcile(con: sqlite3.Connection, broker: SimulatedBroker, policy: Policy, intent_key: str) -> dict[str, Any]:
    """Read broker truth; missing readback leaves uncertainty and blocks new intents."""
    view = broker.get_order_by_client_id(intent_key)
    if view is None:
        con.execute("BEGIN IMMEDIATE")
        try:
            account = _account(con, policy)
            order = con.execute("SELECT status FROM orders WHERE intent_key=? AND account_id=?",
                                (intent_key, policy.account_id)).fetchone()
            if order is None:
                raise AtlasError("gateway: unknown intent")
            if order["status"] == "QUEUED":
                con.execute("COMMIT")
                return {"intent_key": intent_key, "status": "QUEUED"}
            if order["status"] not in TERMINAL:
                con.execute("UPDATE orders SET status='UNKNOWN' WHERE intent_key=?", (intent_key,))
                _event(con, account["account_id"], "BROKER_UNKNOWN", {"intent_key": intent_key})
            con.execute("COMMIT")
            return {"intent_key": intent_key, "status": order["status"] if order["status"] in TERMINAL else "UNKNOWN"}
        except Exception:
            con.execute("ROLLBACK")
            raise
    return _apply_view(con, broker, policy, intent_key, view)


def stop(con: sqlite3.Connection, policy: Policy) -> None:
    con.execute("BEGIN IMMEDIATE")
    try:
        _account(con, policy)
        con.execute("UPDATE accounts SET stopped=1 WHERE account_id=?", (policy.account_id,))
        _event(con, policy.account_id, "EMERGENCY_STOP", {"policy_hash": policy.policy_hash})
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def backup(con: sqlite3.Connection, destination: Path) -> None:
    """Create a consistent, independently openable simulator ledger copy."""
    if destination.exists():
        raise AtlasError("gateway: backup destination exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    verify_audit(con)
    with closing(sqlite3.connect(destination)) as target:
        con.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise AtlasError("gateway: backup integrity check failed")


def status(con: sqlite3.Connection, account_id: str) -> dict[str, Any]:
    verify_audit(con)
    account = con.execute("SELECT * FROM accounts WHERE account_id=?", (account_id,)).fetchone()
    if account is None:
        raise AtlasError("gateway: account not found")
    orders = con.execute("SELECT * FROM orders WHERE account_id=? ORDER BY rowid", (account_id,)).fetchall()
    return {"account_id": account_id, "cash": account["cash"], "shares": account["shares"],
            "stopped": bool(account["stopped"]), "policy_hash": account["policy_hash"],
            "orders": [{key: row[key] for key in ("intent_key", "status", "side", "quantity",
                                                   "limit_price", "broker_order_id", "filled_quantity",
                                                   "average_fill_price", "snapshot_id")} for row in orders],
            "audit_events": con.execute("SELECT COUNT(*) FROM events").fetchone()[0]}
