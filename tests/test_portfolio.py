"""Multi-instrument portfolio accounting and point-in-time failure paths."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from atlas.actions import FIELDS as ACTION_FIELDS
from atlas.core import AtlasError
from atlas.data import FIELDS as BAR_FIELDS, import_csv
from atlas.panel import DECISION_FIELDS, parse_decisions
from atlas.portfolio import parse_config, simulate, verify_report
from atlas.portfolio_demo import run_portfolio_demo, verify_portfolio_demo
from atlas.universe import FIELDS as EVENT_FIELDS, import_universe


class PortfolioTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config_raw = {"initial_cash": "1000", "lookback_sessions": 1, "top_n": 1,
                           "gross_fraction": "0.5", "max_name_fraction": "0.5",
                           "max_volume_participation": "0.1", "fees_bps": "10", "slippage_bps": "5"}
        self.config = parse_config(self.config_raw)
        (self.root / "config.json").write_text(json.dumps(self.config_raw))

    def fixture(self, *, future_close: str = "12", remove_a: bool = False,
                split_ratio: tuple[int, int] | None = None):
        source = {"source_name": "generated-portfolio", "license_reference": "synthetic test",
                  "permitted_non_display": True, "synthetic": True,
                  "venue": "SYNTH", "currency": "INR"}
        universe_source = {**source, "coverage_start": "2026-01-05", "coverage_end": "2026-01-09",
                           "complete_history": True, "includes_delisted": True}
        (self.root / "universe-source.json").write_text(json.dumps(universe_source))
        event_rows = [
            {"event_id": "A-add", "instrument_id": "A", "effective_session": "2026-01-05",
             "available_at": "2026-01-04T10:00:00+00:00", "action": "ADD"},
            {"event_id": "B-add", "instrument_id": "B", "effective_session": "2026-01-05",
             "available_at": "2026-01-04T10:00:00+00:00", "action": "ADD"},
        ]
        if remove_a:
            event_rows.append({"event_id": "A-remove", "instrument_id": "A",
                               "effective_session": "2026-01-08", "available_at": "2026-01-07T10:05:00+00:00",
                               "action": "REMOVE"})
        with (self.root / "events.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=EVENT_FIELDS)
            writer.writeheader()
            writer.writerows(event_rows)
        universe = import_universe(self.root / "events.csv", self.root / "universe-source.json",
                                   self.root / "universes")
        snapshots = []
        for instrument in ("A", "B"):
            (self.root / f"{instrument}-source.json").write_text(json.dumps({**source, "instrument_id": instrument}))
            opens = (["10", "10", "11", "6", "6.5"] if split_ratio else ["10", "10", "11", "12", "13"])
            closes = (["10", "11", future_close, "6.5", "7"] if split_ratio
                      else ["10", "11", future_close, "13", "14"])
            if instrument == "B":
                opens = closes = ["10"] * 5
            with (self.root / f"{instrument}.csv").open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=BAR_FIELDS)
                writer.writeheader()
                for index, day in enumerate(range(5, 10)):
                    if remove_a and instrument == "A" and day >= 8:
                        continue
                    opening = datetime(2026, 1, day, 3, 45, tzinfo=timezone.utc)
                    closing = opening + timedelta(hours=6, minutes=15)
                    lo = min(Decimal(opens[index]), Decimal(closes[index])) - 1
                    hi = max(Decimal(opens[index]), Decimal(closes[index])) + 1
                    writer.writerow({"instrument_id": instrument, "session": opening.date().isoformat(),
                                     "open_at": opening.isoformat(), "close_at": closing.isoformat(),
                                     "available_at": (closing + timedelta(minutes=5)).isoformat(),
                                     "open": opens[index], "high": str(hi), "low": str(lo),
                                     "close": closes[index], "volume": "1000"})
            action_path = None
            if split_ratio and instrument == "A":
                action_path = self.root / "A-actions.csv"
                with action_path.open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=ACTION_FIELDS)
                    writer.writeheader()
                    writer.writerow({"action_id": "A-split", "instrument_id": "A", "kind": "SPLIT",
                                     "ex_session": "2026-01-08", "pay_session": "",
                                     "available_at": "2026-01-07T10:05:00+00:00",
                                     "numerator": str(split_ratio[0]),
                                     "denominator": str(split_ratio[1]), "cash_per_share": ""})
            snapshots.append(import_csv(self.root / f"{instrument}.csv", self.root / f"{instrument}-source.json",
                                        self.root / "snapshots", actions_path=action_path))
        with (self.root / "decisions.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=DECISION_FIELDS)
            writer.writeheader()
            for day in range(5, 10):
                writer.writerow({"session": f"2026-01-{day:02d}",
                                 "decision_at": f"2026-01-{day:02d}T10:10:00+00:00"})
        decisions = parse_decisions((self.root / "decisions.csv").read_bytes())
        return universe, snapshots, decisions

    def test_shared_cash_next_open_costs_benchmark_and_recompute(self) -> None:
        universe, snapshots, decisions = self.fixture()
        report = simulate(universe, snapshots, decisions, self.config)
        first = report["strategy_trades"][0]
        self.assertEqual((first["session"], first["decision_session"], first["instrument_id"], first["side"]),
                         ("2026-01-07", "2026-01-06", "A", "BUY"))
        self.assertEqual(first["quantity"], 45)
        self.assertEqual(Decimal(first["cost"]), Decimal("0.7425"))
        self.assertEqual(report["strategy_curve"][2]["positions"], {"A": 45})
        self.assertEqual(Decimal(report["strategy_curve"][2]["cash"]), Decimal("504.2575"))
        self.assertEqual(Decimal(report["strategy_curve"][2]["equity"]), Decimal("1044.2575"))
        self.assertEqual(report["benchmark_metrics"]["trade_count"], 2)
        self.assertEqual(report["run_id"], simulate(universe, snapshots, decisions, self.config)["run_id"])
        path = self.root / "report.json"
        path.write_text(json.dumps(report))
        self.assertTrue(verify_report(path, universe, snapshots, decisions, self.config)["verified"])
        report["strategy_metrics"]["ending_equity"] = "999999"
        path.write_text(json.dumps(report))
        with self.assertRaisesRegex(AtlasError, "recomputation"):
            verify_report(path, universe, snapshots, decisions, self.config)

    def test_future_close_cannot_change_prior_open_trade(self) -> None:
        base = simulate(*self.fixture(), self.config)
        changed = simulate(*self.fixture(future_close="100"), self.config)
        self.assertEqual(base["strategy_trades"][0], changed["strategy_trades"][0])
        self.assertNotEqual(base["run_id"], changed["run_id"])

    def test_missing_held_mark_and_fractional_split_fail_closed(self) -> None:
        with self.assertRaisesRegex(AtlasError, "missing mark or execution bar"):
            simulate(*self.fixture(remove_a=True), self.config)
        with self.assertRaisesRegex(AtlasError, "fractional split"):
            simulate(*self.fixture(split_ratio=(3, 2)), self.config)

    def test_whole_share_split_changes_holdings_before_ex_open(self) -> None:
        report = simulate(*self.fixture(split_ratio=(2, 1)), self.config)
        self.assertEqual(report["strategy_actions"][0]["shares_after"], 90)
        self.assertEqual(report["benchmark_actions"][0]["shares_after"], 50)
        self.assertEqual(report["strategy_curve"][3]["positions"]["A"], 87)
        self.assertEqual(report["strategy_trades"][1]["side"], "SELL")
        self.assertEqual(report["strategy_trades"][1]["quantity"], 3)

    def test_cli_and_invalid_config(self) -> None:
        universe, snapshots, _ = self.fixture()
        root = Path(__file__).resolve().parents[1]
        common = ["--universe-store", str(self.root / "universes"), "--universe", universe.universe_id,
                  "--snapshot-store", str(self.root / "snapshots"),
                  "--snapshot", snapshots[0].snapshot_id, "--snapshot", snapshots[1].snapshot_id,
                  "--decisions", str(self.root / "decisions.csv"), "--config", str(self.root / "config.json"),
                  "--report", str(self.root / "portfolio-report.json")]
        for command in ("portfolio-sim", "verify-portfolio"):
            run = subprocess.run([sys.executable, "-m", "atlas", command, *common], cwd=root,
                                 capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["verified"], True)
        with self.assertRaises(AtlasError):
            parse_config({**self.config_raw, "gross_fraction": "1.1"})
        with self.assertRaises(AtlasError):
            parse_config({**self.config_raw, "top_n": True})

    def test_prior_volume_cap_records_unmet_target(self) -> None:
        universe, snapshots, decisions = self.fixture()
        config = parse_config({**self.config_raw, "max_volume_participation": "0.001"})
        report = simulate(universe, snapshots, decisions, config)
        self.assertEqual(report["strategy_trades"][0]["quantity"], 1)
        self.assertEqual(report["strategy_target_gaps"][0]["prior_volume_cap_shares"], 1)
        self.assertGreater(report["strategy_target_gaps"][0]["desired_shares"], 1)

    def test_demo_dividend_and_public_verifier(self) -> None:
        output = self.root / "portfolio-demo"
        run = run_portfolio_demo(output)
        self.assertTrue(run["synthetic"])
        report = json.loads((output / "portfolio-report.json").read_text())
        self.assertEqual(report["benchmark_curve"][3]["receivable"], "5.0")
        self.assertEqual(report["benchmark_curve"][4]["receivable"], "0.0")
        self.assertTrue(verify_portfolio_demo(output)["verified"])
        root = Path(__file__).resolve().parents[1]
        verify = subprocess.run([sys.executable, "-m", "atlas", "verify-portfolio-demo", "--output", str(output)],
                                cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(verify.returncode, 0, verify.stderr)
        report["benchmark_curve"][3]["receivable"] = "0"
        (output / "portfolio-report.json").write_text(json.dumps(report))
        with self.assertRaisesRegex(AtlasError, "recomputation"):
            verify_portfolio_demo(output)


if __name__ == "__main__":
    unittest.main()
