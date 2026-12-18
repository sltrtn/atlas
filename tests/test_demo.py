"""Exercise the public one-command paper workflow without external data."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class DemoTest(unittest.TestCase):
    def test_cli_demo_from_clean_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "demo"
            result = subprocess.run(
                [sys.executable, "-m", "atlas", "demo", "--output", str(output)],
                cwd=Path(__file__).resolve().parents[1],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = json.loads(result.stdout)
            self.assertTrue(summary["synthetic"])
            self.assertEqual(summary["paper_status"], "FILLED")
            report = json.loads((output / "report.json").read_text())
            self.assertTrue(report["paper_only"])
            self.assertEqual(report["kind"], "synthetic_engineering_validation")
            self.assertGreater(report["research"]["trade_count"], 0)
            self.assertEqual(report["account"]["orders"][0]["status"], "FILLED")
            self.assertNotEqual(report["decision_snapshot_id"], report["complete_snapshot_id"])
            verification = subprocess.run(
                [sys.executable, "-m", "atlas", "verify-demo", "--output", str(output)],
                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, check=False,
            )
            self.assertEqual(verification.returncode, 0, verification.stderr)
            self.assertTrue(json.loads(verification.stdout)["verified"])
            report["research"]["strategy_metrics"]["total_return"] = "999"
            (output / "report.json").write_text(json.dumps(report))
            tampered = subprocess.run(
                [sys.executable, "-m", "atlas", "verify-demo", "--output", str(output)],
                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, check=False,
            )
            self.assertEqual(tampered.returncode, 2)

    def test_cli_study_demo_with_actions_and_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "study-demo"
            root = Path(__file__).resolve().parents[1]
            result = subprocess.run(
                [sys.executable, "-m", "atlas", "study-demo", "--output", str(output)],
                cwd=root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = json.loads(result.stdout)
            self.assertTrue(summary["synthetic"])
            report = json.loads((output / "study-report.json").read_text())
            self.assertEqual(len(report["train_candidates"]), 3)
            self.assertFalse(report["ready_for_live"])
            self.assertEqual(report["data_provenance"]["action_ids"], ["SYNTH_SPLIT", "SYNTH_DIVIDEND"])
            self.assertGreaterEqual(report["validation"]["action_event_count"], 2)
            self.assertEqual(report["holdout_state"], "SEALED_AFTER_FAILED_VALIDATION")
            self.assertIsNone(report["test"])
            verify = subprocess.run(
                [sys.executable, "-m", "atlas", "verify-study", "--store", str(output / "snapshots"),
                 "--report", str(output / "study-report.json")],
                cwd=root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(verify.returncode, 0, verify.stderr)
            self.assertTrue(json.loads(verify.stdout)["verified"])


if __name__ == "__main__":
    unittest.main()
