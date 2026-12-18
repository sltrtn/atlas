"""Chronological study tests use generated prices, never market data."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from atlas.core import AtlasError
from atlas.data import FIELDS, import_csv
from atlas.study import run_study, validate_study_config


class StudyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = self.root / "snapshots"
        self.csv_path = self.root / "bars.csv"
        self.source_path = self.root / "source.json"
        self.source_path.write_text(json.dumps({
            "source_name": "generated-study-fixture", "license_reference": "synthetic test",
            "permitted_non_display": True, "synthetic": True,
            "instrument_id": "SYNTH", "venue": "TEST", "currency": "INR"}))

    def snapshot(self, *, change_test: bool = False):
        start = datetime(2026, 1, 5, 3, 45, tzinfo=timezone.utc)
        with self.csv_path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            for i in range(60):
                open_at = start + timedelta(days=i)
                close_at = open_at + timedelta(hours=6)
                # A reversible sawtooth provides both trend and reversal windows.
                price = (100 + i // 3 + (i % 7) * 2) if i < 20 else (135 - (i - 20) * 2) if i < 38 else (100 + i - 38)
                if change_test and i >= 38:
                    price += (i - 37) * 5
                writer.writerow({
                    "instrument_id": "SYNTH", "session": open_at.date().isoformat(),
                    "open_at": open_at.isoformat(), "close_at": close_at.isoformat(),
                    "available_at": (close_at + timedelta(minutes=5)).isoformat(),
                    "open": price, "high": price + 2, "low": price - 1,
                    "close": price + 1, "volume": 100000,
                })
        return import_csv(self.csv_path, self.source_path, self.store)

    def config(self, snapshot):
        bars = snapshot.bars
        return validate_study_config({
            "initial_cash": "10000", "lookbacks": [2, 5],
            "train_end": bars[19].session, "validation_end": bars[35].session,
            "test_end": bars[59].session, "embargo_sessions": 2,
            "fees_bps": "10", "slippage_bps": "5",
            "drawdown_penalty": "1", "turnover_penalty": "0.01",
            "validation_max_drawdown": "0.3", "cost_stress_multiplier": "2",
        })

    def test_final_window_cannot_change_parameter_selection(self) -> None:
        original = self.snapshot()
        config = self.config(original)
        first = run_study(original, config)
        changed = self.snapshot(change_test=True)
        second = run_study(changed, config)
        self.assertEqual(first["selected_lookback"], second["selected_lookback"])
        for a, b in zip(first["train_candidates"], second["train_candidates"]):
            self.assertEqual(a["lookback"], b["lookback"])
            self.assertEqual(a["score"], b["score"])
            self.assertEqual(a["train"]["strategy_metrics"], b["train"]["strategy_metrics"])
            self.assertEqual(a["train"]["benchmark_metrics"], b["train"]["benchmark_metrics"])
        self.assertEqual(first["validation"]["strategy_metrics"], second["validation"]["strategy_metrics"])
        self.assertEqual(first["validation"]["benchmark_metrics"], second["validation"]["benchmark_metrics"])
        self.assertNotEqual(first["test"], second["test"])
        self.assertEqual(first["holdout_state"], "OPENED_BY_THIS_RUN")
        self.assertIn("validation_cost_stress", first)
        self.assertIn("test_cost_stress", first)
        self.assertFalse(first["ready_for_live"])
        self.assertEqual(first["manifest"]["windows"]["embargo_sessions"], 2)

    def test_short_or_overlapping_windows_rejected(self) -> None:
        snapshot = self.snapshot()
        config = self.config(snapshot)
        config["validation_end"] = snapshot.bars[20].session
        with self.assertRaisesRegex(AtlasError, "windows too short"):
            run_study(snapshot, config)

    def test_selection_requires_penalty_and_real_cost_stress(self) -> None:
        snapshot = self.snapshot()
        config = self.config(snapshot)
        config["drawdown_penalty"] = "0"
        config["turnover_penalty"] = "0"
        with self.assertRaisesRegex(AtlasError, "penalty required"):
            run_study(snapshot, config)
        config["drawdown_penalty"] = "1"
        config["cost_stress_multiplier"] = "1"
        with self.assertRaisesRegex(AtlasError, "cost stress"):
            run_study(snapshot, config)

    def test_cli_report_verification_and_tamper_rejection(self) -> None:
        snapshot = self.snapshot()
        config_path = self.root / "study.json"
        config_path.write_text(json.dumps(self.config(snapshot)))
        report_path = self.root / "study-report.json"
        root = Path(__file__).resolve().parents[1]
        command = [sys.executable, "-m", "atlas", "study", "--store", str(self.store),
                   "--snapshot", snapshot.snapshot_id, "--config", str(config_path),
                   "--output", str(report_path)]
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        verify = [sys.executable, "-m", "atlas", "verify-study", "--store", str(self.store),
                  "--report", str(report_path)]
        result = subprocess.run(verify, cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["verified"])
        report = json.loads(report_path.read_text())
        report["test"]["excess_return"] = "999"
        report_path.write_text(json.dumps(report))
        result = subprocess.run(verify, cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
