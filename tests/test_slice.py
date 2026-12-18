"""Synthetic fixtures exercise the paper-only vertical slice and rejection paths."""

from __future__ import annotations

import csv
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from atlas.core import AtlasError
from atlas.actions import FIELDS as ACTION_FIELDS
from atlas.data import CALENDAR_FIELDS, FIELDS, import_csv, load_snapshot
from atlas.paper import backup, connect, reconcile, status, stop, submit
from atlas.research import backtest
from atlas.risk import AccountState, evaluate, load_policy


class SliceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = self.root / "store"
        self.csv_path = self.root / "bars.csv"
        self.source_path = self.root / "source.json"
        self.policy_path = self.root / "policy.json"
        self.db_path = self.root / "paper.sqlite"
        self.source = {"source_name": "synthetic-test", "license_reference": "generated fixture",
                       "permitted_non_display": True, "synthetic": True, "instrument_id": "TEST",
                       "venue": "TEST", "currency": "INR"}
        self.policy = {"account_id": "A1", "policy_version": "v1", "strategy_version": "single_instrument_price_momentum_v1",
                       "instrument_id": "TEST", "mode": "paper", "starting_cash": "10000", "target_fraction": "0.3",
                       "max_position_fraction": "0.5", "max_order_notional": "5000", "max_volume_participation": "0.1",
                       "max_bar_age_seconds": 3600, "max_daily_loss_fraction": "0.2", "max_drawdown_fraction": "0.3",
                       "fees_bps": "10", "slippage_bps": "5"}
        self.source_path.write_text(json.dumps(self.source))
        self.policy_path.write_text(json.dumps(self.policy))

    def make_bars(self, count: int = 5, *, late_at: int | None = None, delay_days: int = 2,
                  duplicate: bool = False) -> None:
        start = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
        with self.csv_path.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            for i in range(count):
                open_at = start + timedelta(days=i)
                close_at = open_at + timedelta(hours=6)
                available_at = close_at + timedelta(minutes=5)
                if late_at == i:
                    available_at += timedelta(days=delay_days)
                price = Decimal(100 + i)
                writer.writerow({"instrument_id": "TEST", "session": open_at.date().isoformat(),
                                 "open_at": open_at.isoformat(), "close_at": close_at.isoformat(),
                                 "available_at": available_at.isoformat(), "open": str(price),
                                 "high": str(price + 2), "low": str(price - 1), "close": str(price + 1),
                                 "volume": 100000})
                if duplicate and i == 1:
                    writer.writerow({"instrument_id": "TEST", "session": open_at.date().isoformat(),
                                     "open_at": open_at.isoformat(), "close_at": close_at.isoformat(),
                                     "available_at": available_at.isoformat(), "open": str(price),
                                     "high": str(price + 2), "low": str(price - 1), "close": str(price + 1),
                                     "volume": 100000})

    def make_calendar(self) -> Path:
        calendar = self.root / "calendar.csv"
        with self.csv_path.open(newline="") as stream:
            bars = list(csv.DictReader(stream))
        with calendar.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CALENDAR_FIELDS)
            writer.writeheader()
            writer.writerows({key: bar[key] for key in CALENDAR_FIELDS} for bar in bars)
        return calendar

    def make_actions(self, rows: list[dict[str, str]] | None = None) -> Path:
        path = self.root / "actions.csv"
        with path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=ACTION_FIELDS)
            writer.writeheader()
            writer.writerows(rows or [])
        return path

    def test_import_is_immutable_and_detects_tamper(self) -> None:
        self.make_bars()
        first = import_csv(self.csv_path, self.source_path, self.store)
        self.assertEqual(first.snapshot_id, import_csv(self.csv_path, self.source_path, self.store).snapshot_id)
        self.assertEqual(len(load_snapshot(self.store, first.snapshot_id).bars), 5)
        (self.store / first.snapshot_id / "bars.json").write_text("[]")
        with self.assertRaisesRegex(AtlasError, "checksum"):
            load_snapshot(self.store, first.snapshot_id)

    def test_unlicensed_and_duplicate_data_never_publish(self) -> None:
        self.make_bars(duplicate=True)
        with self.assertRaisesRegex(AtlasError, "duplicate"):
            import_csv(self.csv_path, self.source_path, self.store)
        self.assertFalse(self.store.exists())
        self.make_bars()
        self.source["permitted_non_display"] = False
        self.source_path.write_text(json.dumps(self.source))
        with self.assertRaisesRegex(AtlasError, "permission"):
            import_csv(self.csv_path, self.source_path, self.store)

    def test_calendar_detects_missing_session(self) -> None:
        self.make_bars(5)
        calendar = self.make_calendar()
        with self.csv_path.open(newline="") as stream:
            bars = list(csv.DictReader(stream))
        snap = import_csv(self.csv_path, self.source_path, self.store, calendar_path=calendar)
        self.assertTrue(snap.manifest["calendar_verified"])
        self.assertEqual(load_snapshot(self.store, snap.snapshot_id).snapshot_id, snap.snapshot_id)
        with calendar.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CALENDAR_FIELDS)
            writer.writeheader()
            writer.writerows({key: bar[key] for key in CALENDAR_FIELDS} for bar in bars if bar["session"] != "2026-01-07")
        with self.assertRaisesRegex(AtlasError, "missing"):
            import_csv(self.csv_path, self.source_path, self.store, calendar_path=calendar)

    def test_backtest_reproducible_and_no_future_signal(self) -> None:
        self.make_bars()
        snap = import_csv(self.csv_path, self.source_path, self.store)
        a = backtest(snap, initial_cash="10000", lookback=2, fees_bps="10", slippage_bps="5")
        b = backtest(snap, initial_cash="10000", lookback=2, fees_bps="10", slippage_bps="5")
        self.assertEqual(a, b)
        self.assertEqual(a["trade_count"], 1)
        self.assertIn("max_drawdown", a["strategy_metrics"])
        self.make_bars(late_at=2)
        delayed = import_csv(self.csv_path, self.source_path, self.store)
        c = backtest(delayed, initial_cash="10000", lookback=2, fees_bps="10", slippage_bps="5")
        self.assertEqual(c["skipped_stale_signals"], 1)
        self.assertEqual(c["trade_count"], 1)  # later valid signal remains possible
        self.make_bars(late_at=0, delay_days=5)
        delayed_anchor = import_csv(self.csv_path, self.source_path, self.store)
        d = backtest(delayed_anchor, initial_cash="10000", lookback=2, fees_bps="10", slippage_bps="5")
        self.assertEqual(d["skipped_stale_signals"], 1)
        self.assertEqual(d["trade_count"], 1)

    def test_risk_fail_closed(self) -> None:
        self.make_bars(4)
        snap = import_csv(self.csv_path, self.source_path, self.store)
        policy = load_policy(self.policy_path)
        bar = snap.bars[-1]
        state = AccountState(Decimal(10000), 0, Decimal(10000), Decimal(10000), False, False)
        good = evaluate(policy, state, bar, side="BUY", quantity=20,
                        now=bar.available_at + timedelta(minutes=1), intent_key="a", synthetic=True, calendar_verified=False)
        self.assertEqual(good.status, "PASS")
        stale = evaluate(policy, state, bar, side="BUY", quantity=20,
                         now=bar.available_at + timedelta(hours=2), intent_key="b", synthetic=True, calendar_verified=False)
        self.assertEqual(stale.status, "ABSTAIN")
        stopped = evaluate(policy,
                           AccountState(state.cash, state.shares, state.day_start_equity, state.peak_equity, True, False),
                           bar, side="BUY", quantity=20, now=bar.available_at, intent_key="c", synthetic=True, calendar_verified=False)
        self.assertEqual(stopped.status, "REJECT")
        huge = evaluate(policy, state, bar, side="BUY", quantity=1000,
                        now=bar.available_at, intent_key="d", synthetic=True, calendar_verified=False)
        self.assertEqual(huge.status, "REJECT")

    def test_real_data_without_calendar_cannot_submit_paper_order(self) -> None:
        self.make_bars(4)
        self.source["synthetic"] = False
        self.source_path.write_text(json.dumps(self.source))
        snap = import_csv(self.csv_path, self.source_path, self.store)
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            result = submit(con, snap, policy, lookback=2, now=snap.bars[-1].available_at)
            self.assertEqual(result["status"], "ABSTAIN")
            self.assertIn("CALENDAR_UNVERIFIED", result["reasons"])
            self.assertIn("ACTIONS_UNDECLARED", result["reasons"])
            self.assertEqual(status(con, "A1")["orders"], [])

    def test_non_synthetic_paper_requires_calendar_on_reconcile(self) -> None:
        self.make_bars(4)
        self.source["synthetic"] = False
        self.source_path.write_text(json.dumps(self.source))
        first = import_csv(self.csv_path, self.source_path, self.store,
                           calendar_path=self.make_calendar(), actions_path=self.make_actions())
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            self.assertEqual(submit(con, first, policy, lookback=2,
                                    now=first.bars[-1].available_at)["status"], "PENDING")
        self.make_bars(5)
        second_unverified = import_csv(self.csv_path, self.source_path, self.store,
                                       actions_path=self.make_actions())
        with closing(connect(self.db_path)) as con:
            with self.assertRaisesRegex(AtlasError, "calendar unverified"):
                reconcile(con, second_unverified, policy, now=second_unverified.bars[-1].available_at)
        second = import_csv(self.csv_path, self.source_path, self.store,
                            calendar_path=self.make_calendar(), actions_path=self.make_actions())
        with closing(connect(self.db_path)) as con:
            self.assertEqual(reconcile(con, second, policy, now=second.bars[-1].available_at)[0]["status"], "FILLED")

    def test_split_adjusts_benchmark_and_signal_history(self) -> None:
        self.make_bars(6)
        with self.csv_path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        for row, price in zip(rows, (100, 101, 102, 50, 51, 52)):
            row.update(open=str(price), high=str(price + 2), low=str(price - 1), close=str(price + 1))
        with self.csv_path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        split = {"action_id": "S1", "instrument_id": "TEST", "kind": "SPLIT",
                 "ex_session": rows[3]["session"], "pay_session": "",
                 "available_at": rows[2]["available_at"], "numerator": "2", "denominator": "1",
                 "cash_per_share": ""}
        snap = import_csv(self.csv_path, self.source_path, self.store, actions_path=self.make_actions([split]))
        self.assertEqual(len(load_snapshot(self.store, snap.snapshot_id).actions), 1)
        report = backtest(snap, initial_cash="1000", lookback=2, fees_bps="0", slippage_bps="0")
        self.assertEqual(report["benchmark_metrics"]["ending_equity"], "1060")
        self.assertEqual(report["corporate_action_events"][0]["benchmark_shares"], 20)
        self.assertTrue(report["actions_supplied"])
        split["available_at"] = rows[3]["close_at"]
        with self.assertRaisesRegex(AtlasError, "unavailable"):
            import_csv(self.csv_path, self.source_path, self.store, actions_path=self.make_actions([split]))

    def test_reverse_split_rejects_fractional_entitlement(self) -> None:
        self.make_bars(6)
        with self.csv_path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        split = {"action_id": "R1", "instrument_id": "TEST", "kind": "SPLIT",
                 "ex_session": rows[3]["session"], "pay_session": "",
                 "available_at": rows[2]["available_at"], "numerator": "1", "denominator": "3",
                 "cash_per_share": ""}
        snap = import_csv(self.csv_path, self.source_path, self.store, actions_path=self.make_actions([split]))
        with self.assertRaisesRegex(AtlasError, "fractional entitlement"):
            backtest(snap, initial_cash="1000", lookback=2, fees_bps="0", slippage_bps="0")

    def test_action_snapshot_tamper_and_same_day_combination_rejected(self) -> None:
        self.make_bars(5)
        with self.csv_path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        split = {"action_id": "S3", "instrument_id": "TEST", "kind": "SPLIT",
                 "ex_session": rows[3]["session"], "pay_session": "",
                 "available_at": rows[2]["available_at"], "numerator": "2", "denominator": "1",
                 "cash_per_share": ""}
        path = self.make_actions([split])
        snap = import_csv(self.csv_path, self.source_path, self.store, actions_path=path)
        (self.store / snap.snapshot_id / "actions.json").write_text("[]")
        with self.assertRaisesRegex(AtlasError, "checksum"):
            load_snapshot(self.store, snap.snapshot_id)
        dividend = {"action_id": "D3", "instrument_id": "TEST", "kind": "DIVIDEND",
                    "ex_session": rows[3]["session"], "pay_session": rows[4]["session"],
                    "available_at": rows[2]["available_at"], "numerator": "", "denominator": "",
                    "cash_per_share": "1"}
        with self.assertRaisesRegex(AtlasError, "simultaneous"):
            import_csv(self.csv_path, self.source_path, self.store,
                       actions_path=self.make_actions([split, dividend]))

    def test_dividend_entitlement_and_payment_do_not_double_count(self) -> None:
        self.make_bars(6)
        with self.csv_path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        dividend = {"action_id": "D1", "instrument_id": "TEST", "kind": "DIVIDEND",
                    "ex_session": rows[2]["session"], "pay_session": rows[4]["session"],
                    "available_at": rows[1]["available_at"], "numerator": "", "denominator": "",
                    "cash_per_share": "2"}
        actions = self.make_actions([dividend])
        full = import_csv(self.csv_path, self.source_path, self.store, actions_path=actions)
        paid = backtest(full, initial_cash="1000", lookback=2, fees_bps="0", slippage_bps="0")
        self.assertEqual(paid["benchmark_metrics"]["ending_equity"], "1080")
        self.assertEqual(paid["benchmark_ending_receivable"], "0")
        self.make_bars(4)
        truncated = import_csv(self.csv_path, self.source_path, self.store, actions_path=actions)
        unpaid = backtest(truncated, initial_cash="1000", lookback=2, fees_bps="0", slippage_bps="0")
        self.assertEqual(unpaid["benchmark_ending_receivable"], "20")

    def test_paper_rejects_intervening_corporate_action(self) -> None:
        self.make_bars(4)
        first = import_csv(self.csv_path, self.source_path, self.store, actions_path=self.make_actions())
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            self.assertEqual(submit(con, first, policy, lookback=2,
                                    now=first.bars[-1].available_at)["status"], "PENDING")
        self.make_bars(5)
        with self.csv_path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        split = {"action_id": "S2", "instrument_id": "TEST", "kind": "SPLIT",
                 "ex_session": rows[4]["session"], "pay_session": "",
                 "available_at": rows[3]["available_at"], "numerator": "2", "denominator": "1",
                 "cash_per_share": ""}
        second = import_csv(self.csv_path, self.source_path, self.store,
                            actions_path=self.make_actions([split]))
        with closing(connect(self.db_path)) as con:
            result = reconcile(con, second, policy, now=second.bars[-1].available_at)
            self.assertEqual(result[0]["reason"], "CORPORATE_ACTION_REVIEW")

    def test_stale_data_does_not_change_account_marks(self) -> None:
        self.make_bars(4)
        snap = import_csv(self.csv_path, self.source_path, self.store)
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            result = submit(con, snap, policy, lookback=2,
                            now=snap.bars[-1].available_at + timedelta(hours=2))
            self.assertEqual(result["status"], "ABSTAIN")
            self.assertIn("STALE_OR_FUTURE_DATA", result["reasons"])
            row = con.execute("SELECT last_session FROM accounts WHERE account_id='A1'").fetchone()
            self.assertIsNone(row["last_session"])

    def test_paper_restart_idempotency_fill_and_backup(self) -> None:
        self.make_bars(4)
        first = import_csv(self.csv_path, self.source_path, self.store)
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            result = submit(con, first, policy, lookback=2, now=first.bars[-1].available_at + timedelta(minutes=1))
            self.assertEqual(result["status"], "PENDING")
            duplicate = submit(con, first, policy, lookback=2, now=first.bars[-1].available_at + timedelta(minutes=1))
            self.assertTrue(duplicate["duplicate"])
            self.assertEqual(reconcile(con, first, policy, now=first.bars[-1].available_at), [])
        self.make_bars(5)
        second = import_csv(self.csv_path, self.source_path, self.store)
        with closing(connect(self.db_path)) as con:
            self.assertEqual(reconcile(con, second, policy, now=second.bars[-1].close_at), [])
            filled = reconcile(con, second, policy, now=second.bars[-1].available_at)
            self.assertEqual(filled[0]["status"], "FILLED")
            self.assertEqual(reconcile(con, second, policy, now=second.bars[-1].available_at), [])
            state = status(con, "A1")
            self.assertGreater(state["shares"], 0)
            self.assertEqual(len(state["orders"]), 1)
            backup(con, self.root / "backup.sqlite")
        with closing(connect(self.root / "backup.sqlite")) as restored:
            self.assertEqual(status(restored, "A1"), state)

    def test_emergency_stop_persists(self) -> None:
        self.make_bars(4)
        snap = import_csv(self.csv_path, self.source_path, self.store)
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            stop(con, policy)
        with closing(connect(self.db_path)) as con:
            result = submit(con, snap, policy, lookback=2, now=snap.bars[-1].available_at)
            self.assertEqual(result["status"], "REJECT")
            self.assertIn("EMERGENCY_STOP", result["reasons"])

    def test_emergency_stop_rejects_pending_paper_intent(self) -> None:
        self.make_bars(4)
        first = import_csv(self.csv_path, self.source_path, self.store)
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            result = submit(con, first, policy, lookback=2, now=first.bars[-1].available_at)
            self.assertEqual(result["status"], "PENDING")
            stop(con, policy)
            state = status(con, "A1")
            self.assertTrue(state["stopped"])
            self.assertEqual(state["orders"][0]["reject_reason"], "EMERGENCY_STOP")
        self.make_bars(5)
        second = import_csv(self.csv_path, self.source_path, self.store)
        with closing(connect(self.db_path)) as con:
            self.assertEqual(reconcile(con, second, policy, now=second.bars[-1].available_at), [])
            self.assertEqual(status(con, "A1")["shares"], 0)

    def test_gap_rejects_fill_without_spending_cash(self) -> None:
        self.make_bars(4)
        first = import_csv(self.csv_path, self.source_path, self.store)
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            self.assertEqual(submit(con, first, policy, lookback=2,
                                    now=first.bars[-1].available_at)["status"], "PENDING")
        self.make_bars(5)
        lines = self.csv_path.read_text().splitlines()
        last = lines[-1].split(",")
        for field, value in {"open": "1000", "high": "1002", "low": "999", "close": "1001"}.items():
            last[FIELDS.index(field)] = value
        lines[-1] = ",".join(last)
        self.csv_path.write_text("\n".join(lines) + "\n")
        second = import_csv(self.csv_path, self.source_path, self.store)
        with closing(connect(self.db_path)) as con:
            result = reconcile(con, second, policy, now=second.bars[-1].available_at)
            self.assertEqual(result[0]["reason"], "GAP_EXCEEDS_CASH")
            self.assertEqual(status(con, "A1")["cash"], "10000")

    def test_audit_tamper_stops_recovery(self) -> None:
        self.make_bars(4)
        snap = import_csv(self.csv_path, self.source_path, self.store)
        policy = load_policy(self.policy_path)
        with closing(connect(self.db_path)) as con:
            submit(con, snap, policy, lookback=2, now=snap.bars[-1].available_at)
            con.execute("UPDATE events SET payload='{}' WHERE id=1")
        with self.assertRaisesRegex(AtlasError, "audit chain"):
            connect(self.db_path)

    def test_unknown_schema_fails_closed(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as con:
            con.execute("PRAGMA user_version=99")
        with self.assertRaisesRegex(AtlasError, "unsupported schema"):
            connect(self.db_path)


if __name__ == "__main__":
    unittest.main()
