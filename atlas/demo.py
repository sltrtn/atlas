"""Deterministic synthetic end-to-end paper demonstration.

This module is intentionally separate from production intake. Its values are
scenario fixtures, not market data or account defaults.
"""

from __future__ import annotations

import csv
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from decimal import InvalidOperation
import json
from pathlib import Path
import sqlite3
from typing import Any

from .core import AtlasError, canonical
from .data import CALENDAR_FIELDS, FIELDS, import_csv, load_snapshot
from .actions import FIELDS as ACTION_FIELDS
from .paper import connect, reconcile, status, submit
from .research import backtest
from .risk import load_policy
from .study import run_study, validate_study_config

PRICES = (100, 101, 102, 103, 104, 103, 102, 101, 102, 103, 104, 105, 106, 107, 108, 109)


def _sessions() -> list[date]:
    result: list[date] = []
    day = date(2026, 1, 5)
    while len(result) < len(PRICES):
        if day.weekday() < 5:
            result.append(day)
        day += timedelta(days=1)
    return result


def _write_csv(path: Path, count: int) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for session, price_int in zip(_sessions()[:count], PRICES[:count]):
            open_at = datetime.combine(session, time(3, 45), timezone.utc)
            close_at = datetime.combine(session, time(10, 0), timezone.utc)
            price = Decimal(price_int)
            writer.writerow({
                "instrument_id": "SYNTH_EQ_1", "session": session.isoformat(),
                "open_at": open_at.isoformat(), "close_at": close_at.isoformat(),
                "available_at": (close_at + timedelta(minutes=5)).isoformat(),
                "open": str(price), "high": str(price + 2), "low": str(price - 1),
                "close": str(price + 1), "volume": 100000,
            })


def run_demo(output: Path) -> dict[str, Any]:
    """Build a complete paper run in a fresh directory; never place real orders."""
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise AtlasError("demo: output directory must be empty")
    output.mkdir(parents=True, exist_ok=True)
    source = {
        "source_name": "atlas-deterministic-synthetic-fixture",
        "license_reference": "generated locally; no external market data",
        "permitted_non_display": True, "synthetic": True,
        "instrument_id": "SYNTH_EQ_1", "venue": "SYNTHETIC", "currency": "INR",
    }
    policy_doc = {
        "account_id": "DEMO_ONLY", "policy_version": "demo-v1",
        "strategy_version": "single_instrument_price_momentum_v1",
        "instrument_id": "SYNTH_EQ_1", "mode": "paper", "starting_cash": "10000",
        "target_fraction": "0.3", "max_position_fraction": "0.5",
        "max_order_notional": "5000", "max_volume_participation": "0.1",
        "max_bar_age_seconds": 3600, "max_daily_loss_fraction": "0.2",
        "max_drawdown_fraction": "0.3", "fees_bps": "10", "slippage_bps": "5",
    }
    csv_path = output / "synthetic_bars.csv"
    source_path = output / "source.json"
    policy_path = output / "paper_policy.json"
    store = output / "snapshots"
    db = output / "paper.sqlite"
    source_path.write_bytes(canonical(source))
    policy_path.write_bytes(canonical(policy_doc))
    policy = load_policy(policy_path)
    _write_csv(csv_path, len(PRICES) - 1)
    decision_snapshot = import_csv(csv_path, source_path, store)
    decision_at = decision_snapshot.bars[-1].available_at + timedelta(minutes=1)
    with closing(connect(db)) as con:
        pending = submit(con, decision_snapshot, policy, lookback=3, now=decision_at)
        if pending["status"] != "PENDING":
            raise AtlasError(f"demo: expected paper intent, got {pending['status']}")
        if reconcile(con, decision_snapshot, policy, now=decision_at):
            raise AtlasError("demo: order filled before next bar")
    _write_csv(csv_path, len(PRICES))
    complete_snapshot = import_csv(csv_path, source_path, store)
    research = backtest(complete_snapshot, initial_cash="10000", lookback=3,
                        fees_bps="10", slippage_bps="5")
    with closing(connect(db)) as con:
        settled = reconcile(con, complete_snapshot, policy, now=complete_snapshot.bars[-1].available_at)
        account = status(con, policy.account_id)
    if len(settled) != 1 or settled[0]["status"] != "FILLED":
        raise AtlasError("demo: expected exactly one paper fill")
    report = {
        "kind": "synthetic_engineering_validation",
        "paper_only": True,
        "data_claim": "Generated fixture; no market prices or profitability evidence",
        "decision_snapshot_id": decision_snapshot.snapshot_id,
        "complete_snapshot_id": complete_snapshot.snapshot_id,
        "research": research, "pending_intent": pending,
        "settlement": settled, "account": account,
        "limitations": ["single synthetic instrument", "daily bars", "simplified open fills",
                        "no corporate actions, exchange calendar, live feed, or broker"],
    }
    (output / "report.json").write_bytes(canonical(report))
    return {"output": str(output.resolve()), "report": str((output / "report.json").resolve()),
            "run_id": research["run_id"], "paper_status": settled[0]["status"], "synthetic": True}


def verify_demo(output: Path) -> dict[str, Any]:
    try:
        return _verify_demo(output)
    except (KeyError, IndexError, TypeError, InvalidOperation, sqlite3.DatabaseError) as exc:
        raise AtlasError("demo verification: invalid artifact structure or ledger") from exc


def _verify_demo(output: Path) -> dict[str, Any]:
    """Recompute the report and inspect the persisted paper ledger and audit chain."""
    try:
        report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError("demo verification: report missing or malformed") from exc
    if report.get("kind") != "synthetic_engineering_validation" or report.get("paper_only") is not True:
        raise AtlasError("demo verification: wrong report type")
    decision = load_snapshot(output / "snapshots", report["decision_snapshot_id"])
    complete = load_snapshot(output / "snapshots", report["complete_snapshot_id"])
    if (not decision.manifest["source"]["synthetic"] or
            decision.manifest["source"] != complete.manifest["source"] or
            complete.bars[:len(decision.bars)] != decision.bars or
            len(complete.bars) != len(decision.bars) + 1):
        raise AtlasError("demo verification: snapshot lineage mismatch")
    config = report["research"]["manifest"]["config"]
    recomputed = backtest(complete, initial_cash=config["initial_cash"], lookback=config["lookback"],
                          fees_bps=config["fees_bps"], slippage_bps=config["slippage_bps"])
    if recomputed != report["research"]:
        raise AtlasError("demo verification: research report differs from recomputation")
    policy = load_policy(output / "paper_policy.json")
    if not (output / "paper.sqlite").is_file():
        raise AtlasError("demo verification: paper ledger missing")
    with closing(connect(output / "paper.sqlite")) as con:
        account = status(con, policy.account_id)
    if account != report["account"] or len(account["orders"]) != 1:
        raise AtlasError("demo verification: ledger differs from report")
    order = account["orders"][0]
    if (order["status"] != "FILLED" or order["intent_key"] != report["pending_intent"]["intent_key"] or
            report["settlement"][0]["intent_key"] != order["intent_key"] or
            report["settlement"][0]["price"] != order["fill_price"]):
        raise AtlasError("demo verification: paper order mismatch")
    cost = Decimal(report["settlement"][0]["cost"])
    notional = Decimal(order["fill_price"]) * order["quantity"]
    expected_cash = policy.starting_cash - notional - cost if order["side"] == "BUY" else policy.starting_cash + notional - cost
    if Decimal(account["cash"]) != expected_cash or account["shares"] != order["quantity"]:
        raise AtlasError("demo verification: paper accounting mismatch")
    return {"verified": True, "run_id": recomputed["run_id"], "synthetic": True,
            "checks": ["snapshot_checksums", "snapshot_lineage", "research_recomputation",
                       "audit_chain", "ledger_report_match", "cash_and_shares"]}


def run_study_demo(output: Path) -> dict[str, Any]:
    """Build a synthetic split/dividend study across chronological windows."""
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise AtlasError("study demo: output directory must be empty")
    output.mkdir(parents=True, exist_ok=True)
    source = {"source_name": "atlas-synthetic-study-fixture",
              "license_reference": "generated locally; no external market data",
              "permitted_non_display": True, "synthetic": True,
              "instrument_id": "SYNTH_STUDY", "venue": "SYNTHETIC", "currency": "INR"}
    (output / "source.json").write_bytes(canonical(source))
    sessions: list[date] = []
    day = date(2026, 1, 5)
    while len(sessions) < 90:
        if day.weekday() < 5:
            sessions.append(day)
        day += timedelta(days=1)
    csv_path = output / "bars.csv"
    calendar_path = output / "calendar.csv"
    rows: list[dict[str, str | int]] = []
    for index, session in enumerate(sessions):
        opening = datetime.combine(session, time(3, 45), timezone.utc)
        closing = datetime.combine(session, time(10, 0), timezone.utc)
        economic_price = Decimal(100 + index // 4 + (index % 12) * 3)
        price = economic_price / (2 if index >= 50 else 1)
        rows.append({"instrument_id": "SYNTH_STUDY", "session": session.isoformat(),
                     "open_at": opening.isoformat(), "close_at": closing.isoformat(),
                     "available_at": (closing + timedelta(minutes=5)).isoformat(),
                     "open": str(price), "high": str(price + 2), "low": str(price - 1),
                     "close": str(price + 1), "volume": 100000})
    with csv_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    with calendar_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CALENDAR_FIELDS)
        writer.writeheader()
        writer.writerows({key: row[key] for key in CALENDAR_FIELDS} for row in rows)
    actions = [
        {"action_id": "SYNTH_SPLIT", "instrument_id": "SYNTH_STUDY", "kind": "SPLIT",
         "ex_session": rows[50]["session"], "pay_session": "", "available_at": rows[49]["available_at"],
         "numerator": "2", "denominator": "1", "cash_per_share": ""},
        {"action_id": "SYNTH_DIVIDEND", "instrument_id": "SYNTH_STUDY", "kind": "DIVIDEND",
         "ex_session": rows[55]["session"], "pay_session": rows[60]["session"],
         "available_at": rows[54]["available_at"], "numerator": "", "denominator": "",
         "cash_per_share": "1.5"},
    ]
    actions_path = output / "actions.csv"
    with actions_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=ACTION_FIELDS)
        writer.writeheader()
        writer.writerows(actions)
    store = output / "snapshots"
    snapshot = import_csv(csv_path, output / "source.json", store,
                          calendar_path=calendar_path, actions_path=actions_path)
    config = validate_study_config({
        "initial_cash": "10000", "lookbacks": [3, 7, 10],
        "train_end": rows[39]["session"], "validation_end": rows[64]["session"],
        "test_end": rows[89]["session"], "embargo_sessions": 2,
        "fees_bps": "10", "slippage_bps": "5", "drawdown_penalty": "1",
        "turnover_penalty": "0.01", "validation_max_drawdown": "0.3",
        "cost_stress_multiplier": "2",
    })
    (output / "study-config.json").write_bytes(canonical(config))
    report = run_study(snapshot, config)
    report_path = output / "study-report.json"
    report_path.write_bytes(canonical(report))
    return {"output": str(output.resolve()), "report": str(report_path.resolve()),
            "snapshot_id": snapshot.snapshot_id, "study_id": report["study_id"],
            "selected_lookback": report["selected_lookback"], "status": report["status"],
            "synthetic": True}
