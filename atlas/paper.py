"""Local paper ledger with durable idempotency, audit events, and next-bar fills."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR
import json
from pathlib import Path
import sqlite3
from typing import Any

from .core import AtlasError, Bar, canonical, digest
from .data import Snapshot
from .research import point_in_time_momentum
from .risk import AccountState, Policy, evaluate


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    version = con.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, 1):
        con.close()
        raise AtlasError(f"paper: unsupported schema version {version}")
    if version == 0 and con.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
        con.close()
        raise AtlasError("paper: unversioned database requires manual migration")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS accounts (
      account_id TEXT PRIMARY KEY, policy_hash TEXT NOT NULL, cash TEXT NOT NULL,
      shares INTEGER NOT NULL CHECK(shares >= 0), day_start_equity TEXT NOT NULL,
      peak_equity TEXT NOT NULL, stopped INTEGER NOT NULL CHECK(stopped IN (0,1)),
      last_session TEXT
    );
    CREATE TABLE IF NOT EXISTS orders (
      intent_key TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(account_id),
      strategy_version TEXT NOT NULL, side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),
      quantity INTEGER NOT NULL CHECK(quantity > 0), decision_session TEXT NOT NULL,
      decision_at TEXT NOT NULL, decision_bar_hash TEXT NOT NULL, snapshot_id TEXT NOT NULL,
      source_hash TEXT NOT NULL, policy_hash TEXT NOT NULL, cost_rate TEXT NOT NULL,
      status TEXT NOT NULL CHECK(status IN ('PENDING','FILLED','REJECTED')),
      fill_session TEXT, fill_price TEXT, reject_reason TEXT
    );
    CREATE TABLE IF NOT EXISTS events (
      id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
      event_type TEXT NOT NULL, event_at TEXT NOT NULL, payload TEXT NOT NULL,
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
    for row in con.execute("SELECT account_id,event_type,event_at,payload,previous_hash,event_hash FROM events ORDER BY id"):
        try:
            payload = json.loads(row["payload"])
        except json.JSONDecodeError as exc:
            raise AtlasError("paper: audit payload corrupted") from exc
        body = {"account_id": row["account_id"], "event_type": row["event_type"], "event_at": row["event_at"],
                "payload": payload, "previous_hash": previous}
        if row["previous_hash"] != previous or row["event_hash"] != digest(canonical(body)):
            raise AtlasError("paper: audit chain mismatch")
        previous = row["event_hash"]


def _event(con: sqlite3.Connection, account_id: str, kind: str, payload: dict[str, Any]) -> None:
    prior = con.execute("SELECT event_hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
    previous = prior[0] if prior else "0" * 64
    event_at = datetime.now(timezone.utc).isoformat()
    body = {"account_id": account_id, "event_type": kind, "event_at": event_at,
            "payload": payload, "previous_hash": previous}
    con.execute("INSERT INTO events(account_id,event_type,event_at,payload,previous_hash,event_hash) VALUES(?,?,?,?,?,?)",
                (account_id, kind, event_at, canonical(payload).decode(), previous, digest(canonical(body))))


def _account(con: sqlite3.Connection, policy: Policy) -> sqlite3.Row:
    row = con.execute("SELECT * FROM accounts WHERE account_id=?", (policy.account_id,)).fetchone()
    if row is None:
        con.execute("INSERT INTO accounts VALUES(?,?,?,?,?,?,?,?)",
                    (policy.account_id, policy.policy_hash, str(policy.starting_cash), 0,
                     str(policy.starting_cash), str(policy.starting_cash), 0, None))
        _event(con, policy.account_id, "ACCOUNT_OPENED", {"policy_hash": policy.policy_hash, "starting_cash": str(policy.starting_cash)})
        row = con.execute("SELECT * FROM accounts WHERE account_id=?", (policy.account_id,)).fetchone()
    if row["policy_hash"] != policy.policy_hash:
        raise AtlasError("paper: policy changed; controlled policy migration not implemented")
    return row


def submit(con: sqlite3.Connection, snapshot: Snapshot, policy: Policy, *, lookback: int, now: datetime) -> dict[str, Any]:
    if not isinstance(lookback, int) or isinstance(lookback, bool) or lookback < 1 or len(snapshot.bars) <= lookback:
        raise AtlasError("paper: insufficient history for signal")
    if snapshot.manifest["source"]["instrument_id"] != policy.instrument_id:
        raise AtlasError("paper: instrument mismatch")
    if now.tzinfo is None:
        raise AtlasError("paper: timezone-aware now required")
    bar = snapshot.bars[-1]
    anchor = snapshot.bars[-1 - lookback]
    if anchor.available_at > now or bar.available_at > now:
        raise AtlasError("paper: signal inputs not yet available")
    signal = point_in_time_momentum(snapshot.bars, lookback, snapshot.actions)
    con.execute("BEGIN IMMEDIATE")
    try:
        row = _account(con, policy)
        quality_reasons: list[str] = []
        age = now - bar.available_at
        if age < timedelta(0) or age > timedelta(seconds=policy.max_bar_age_seconds):
            quality_reasons.append("STALE_OR_FUTURE_DATA")
        if not snapshot.manifest["source"]["synthetic"] and not snapshot.manifest.get("calendar_verified", False):
            quality_reasons.append("CALENDAR_UNVERIFIED")
        if not snapshot.manifest["source"]["synthetic"] and not snapshot.manifest.get("actions_supplied", False):
            quality_reasons.append("ACTIONS_UNDECLARED")
        if row["shares"] and any(action.ex_session <= bar.session and
                                 (row["last_session"] is None or action.ex_session > row["last_session"])
                                 for action in snapshot.actions):
            quality_reasons.append("CORPORATE_ACTION_REVIEW")
        if quality_reasons:
            _event(con, policy.account_id, "DATA_ABSTAIN", {"session": bar.session, "reasons": quality_reasons})
            con.execute("COMMIT")
            return {"status": "ABSTAIN", "reasons": quality_reasons, "session": bar.session}
        if row["stopped"]:
            con.execute("COMMIT")
            return {"status": "REJECT", "reasons": ["EMERGENCY_STOP"], "session": bar.session}
        if row["last_session"] != bar.session:
            cash_at_open = Decimal(row["cash"]) + row["shares"] * bar.open
            marked = Decimal(row["cash"]) + row["shares"] * bar.close
            peak = max(Decimal(row["peak_equity"]), marked)
            con.execute("UPDATE accounts SET day_start_equity=?,peak_equity=?,last_session=? WHERE account_id=?",
                        (str(cash_at_open), str(peak), bar.session, policy.account_id))
            _event(con, policy.account_id, "ACCOUNT_MARKED", {"session": bar.session, "equity": str(marked)})
            row = con.execute("SELECT * FROM accounts WHERE account_id=?", (policy.account_id,)).fetchone()
        shares = row["shares"]
        cash = Decimal(row["cash"])
        equity = cash + shares * bar.close
        target_shares = int((equity * policy.target_fraction / bar.close).to_integral_value(rounding=ROUND_FLOOR)) if signal else 0
        side = "BUY" if target_shares > shares else "SELL" if target_shares < shares else None
        if side is None:
            con.execute("COMMIT")
            return {"status": "NO_ACTION", "session": bar.session, "signal": "POSITIVE" if signal else "NONPOSITIVE"}
        quantity = abs(target_shares - shares)
        intent_key = digest(canonical({"account": policy.account_id, "strategy": policy.strategy_version,
                                        "session": bar.session, "side": side}))
        existing = con.execute("SELECT status FROM orders WHERE intent_key=?", (intent_key,)).fetchone()
        if existing:
            con.execute("COMMIT")
            return {"status": existing["status"], "intent_key": intent_key, "duplicate": True}
        pending = con.execute("SELECT 1 FROM orders WHERE account_id=? AND status='PENDING' LIMIT 1", (policy.account_id,)).fetchone()
        state = AccountState(cash, shares, Decimal(row["day_start_equity"]), Decimal(row["peak_equity"]), bool(row["stopped"]), pending is not None)
        verdict = evaluate(policy, state, bar, side=side, quantity=quantity, now=now, intent_key=intent_key,
                           synthetic=snapshot.manifest["source"]["synthetic"],
                           calendar_verified=snapshot.manifest.get("calendar_verified", False))
        if verdict.status != "PASS":
            _event(con, policy.account_id, "RISK_VERDICT", {"intent_key": intent_key, **verdict.as_dict()})
            con.execute("COMMIT")
            return {"status": verdict.status, "reasons": list(verdict.reasons), "intent_key": intent_key}
        rate = (policy.fees_bps + policy.slippage_bps) / Decimal(10000)
        con.execute("""INSERT INTO orders(intent_key,account_id,strategy_version,side,quantity,decision_session,
                   decision_at,decision_bar_hash,snapshot_id,source_hash,policy_hash,cost_rate,status)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'PENDING')""",
                    (intent_key, policy.account_id, policy.strategy_version, side, quantity, bar.session,
                     now.astimezone(timezone.utc).isoformat(), digest(canonical(bar.as_dict())),
                     snapshot.snapshot_id, digest(canonical(snapshot.manifest["source"])), policy.policy_hash, str(rate)))
        _event(con, policy.account_id, "ORDER_PENDING", {"intent_key": intent_key, "side": side, "quantity": quantity,
                                                         "verdict": verdict.as_dict(), "snapshot_id": snapshot.snapshot_id})
        con.execute("COMMIT")
        return {"status": "PENDING", "intent_key": intent_key, "side": side, "quantity": quantity,
                "risk": verdict.as_dict(), "synthetic": snapshot.manifest["source"]["synthetic"]}
    except Exception:
        con.execute("ROLLBACK")
        raise


def reconcile(con: sqlite3.Connection, snapshot: Snapshot, policy: Policy, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Settle pending orders on the first later imported bar; never infer a missing fill."""
    if snapshot.manifest["source"]["instrument_id"] != policy.instrument_id:
        raise AtlasError("paper: instrument mismatch")
    if not snapshot.manifest["source"]["synthetic"] and not snapshot.manifest.get("calendar_verified", False):
        raise AtlasError("paper: new snapshot calendar unverified")
    if not snapshot.manifest["source"]["synthetic"] and not snapshot.manifest.get("actions_supplied", False):
        raise AtlasError("paper: new snapshot corporate actions undeclared")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise AtlasError("paper: timezone-aware now required")
    con.execute("BEGIN IMMEDIATE")
    try:
        account = _account(con, policy)
        pending = con.execute("SELECT * FROM orders WHERE account_id=? AND status='PENDING' ORDER BY decision_at",
                              (policy.account_id,)).fetchall()
        results: list[dict[str, Any]] = []
        bars = {bar.session: bar for bar in snapshot.bars}
        for order in pending:
            if order["source_hash"] != digest(canonical(snapshot.manifest["source"])):
                raise AtlasError("paper: source provenance changed; manual review required")
            prior = bars.get(order["decision_session"])
            if prior is None or digest(canonical(prior.as_dict())) != order["decision_bar_hash"]:
                raise AtlasError("paper: decision bar changed or disappeared; manual review required")
            following = next((bar for bar in snapshot.bars if bar.session > prior.session), None)
            if following is None:
                continue
            if following.available_at > now:
                continue
            if following.open_at <= datetime.fromisoformat(order["decision_at"]):
                raise AtlasError("paper: next bar opened before decision; no valid fill")
            quantity = order["quantity"]
            notional = following.open * quantity
            rate = Decimal(order["cost_rate"])
            cost = notional * rate
            cash = Decimal(account["cash"])
            shares = account["shares"]
            reason = None
            if any(prior.session < action.ex_session <= following.session for action in snapshot.actions):
                reason = "CORPORATE_ACTION_REVIEW"
            equity_at_open = cash + shares * following.open
            projected_shares = shares + quantity if order["side"] == "BUY" else shares - quantity
            if account["stopped"]:
                reason = "EMERGENCY_STOP"
            if reason is None and order["side"] == "BUY" and notional + cost > cash:
                reason = "GAP_EXCEEDS_CASH"
            if reason is None and order["side"] == "SELL" and quantity > shares:
                reason = "POSITION_CHANGED"
            if reason is None and notional > policy.max_order_notional:
                reason = "ORDER_NOTIONAL_LIMIT_AT_OPEN"
            if reason is None and (equity_at_open <= 0 or Decimal(projected_shares) * following.open > equity_at_open * policy.max_position_fraction):
                reason = "POSITION_LIMIT_AT_OPEN"
            if reason is None and equity_at_open < Decimal(account["peak_equity"]) * (1 - policy.max_drawdown_fraction):
                reason = "DRAWDOWN_LIMIT_AT_OPEN"
            if reason:
                con.execute("UPDATE orders SET status='REJECTED',reject_reason=? WHERE intent_key=?", (reason, order["intent_key"]))
                _event(con, policy.account_id, "ORDER_REJECTED", {"intent_key": order["intent_key"], "reason": reason})
                results.append({"intent_key": order["intent_key"], "status": "REJECTED", "reason": reason})
            else:
                new_cash = cash - notional - cost if order["side"] == "BUY" else cash + notional - cost
                new_shares = shares + quantity if order["side"] == "BUY" else shares - quantity
                marked_equity = new_cash + new_shares * following.close
                day_start = cash + shares * following.open
                peak = max(Decimal(account["peak_equity"]), marked_equity)
                con.execute("""UPDATE accounts SET cash=?,shares=?,day_start_equity=?,peak_equity=?,last_session=?
                               WHERE account_id=?""",
                            (str(new_cash), new_shares, str(day_start), str(peak), following.session, policy.account_id))
                con.execute("""UPDATE orders SET status='FILLED',fill_session=?,fill_price=? WHERE intent_key=?""",
                            (following.session, str(following.open), order["intent_key"]))
                _event(con, policy.account_id, "ORDER_FILLED", {"intent_key": order["intent_key"], "session": following.session,
                                                               "price": str(following.open), "cost": str(cost), "quantity": quantity})
                results.append({"intent_key": order["intent_key"], "status": "FILLED", "session": following.session,
                                "price": str(following.open), "cost": str(cost)})
                account = con.execute("SELECT * FROM accounts WHERE account_id=?", (policy.account_id,)).fetchone()
        con.execute("COMMIT")
        return results
    except Exception:
        con.execute("ROLLBACK")
        raise


def stop(con: sqlite3.Connection, policy: Policy) -> None:
    con.execute("BEGIN IMMEDIATE")
    try:
        _account(con, policy)
        con.execute("UPDATE accounts SET stopped=1 WHERE account_id=?", (policy.account_id,))
        pending = con.execute("SELECT intent_key FROM orders WHERE account_id=? AND status='PENDING'", (policy.account_id,)).fetchall()
        for order in pending:
            con.execute("UPDATE orders SET status='REJECTED',reject_reason='EMERGENCY_STOP' WHERE intent_key=?", (order["intent_key"],))
            _event(con, policy.account_id, "ORDER_REJECTED", {"intent_key": order["intent_key"], "reason": "EMERGENCY_STOP"})
        _event(con, policy.account_id, "EMERGENCY_STOP", {"policy_hash": policy.policy_hash})
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def status(con: sqlite3.Connection, account_id: str) -> dict[str, Any]:
    account = con.execute("SELECT * FROM accounts WHERE account_id=?", (account_id,)).fetchone()
    if account is None:
        raise AtlasError("paper: account not found")
    orders = con.execute("SELECT intent_key,side,quantity,decision_session,status,fill_session,fill_price,reject_reason FROM orders WHERE account_id=? ORDER BY decision_at", (account_id,)).fetchall()
    return {"account_id": account_id, "cash": account["cash"], "shares": account["shares"],
            "stopped": bool(account["stopped"]), "orders": [dict(order) for order in orders]}


def backup(con: sqlite3.Connection, destination: Path) -> None:
    if destination.exists():
        raise AtlasError("backup: destination exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(destination)
    try:
        con.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise AtlasError("backup: integrity check failed")
    finally:
        target.close()
