"""Synthetic daily reliability soak verification."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from atlas.core import AtlasError
from atlas.soak import daily_soak, soak_report


class SoakTest(unittest.TestCase):
    def test_weekly_report_detects_missing_day_and_tamper(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "soak"
            first = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
            one = daily_soak(output, now=first)
            self.assertEqual(one["date"], "2026-12-18")
            self.assertFalse(one["existing"])
            self.assertTrue(daily_soak(output, now=first)["existing"])
            report = soak_report(output, start=date(2026, 12, 18), days=2)
            self.assertFalse(report["complete"])
            self.assertEqual([run["status"] for run in report["runs"]], ["VERIFIED", "MISSING"])
            daily_soak(output, now=first + timedelta(days=1))
            self.assertTrue(soak_report(output, start=date(2026, 12, 18), days=2)["complete"])
            artifact = output / "runs" / "2026-12-19" / "gateway-report.json"
            saved = json.loads(artifact.read_text())
            saved["account"]["cash"] = "999999"
            artifact.write_text(json.dumps(saved))
            self.assertEqual(soak_report(output, start=date(2026, 12, 18), days=2)["runs"][1]["status"], "FAILED")
            with self.assertRaises(AtlasError):
                daily_soak(output, now=first + timedelta(days=1))

    def test_cli_daily_soak_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(__file__).resolve().parents[1]
            output = Path(temp) / "soak"
            one = subprocess.run([sys.executable, "-m", "atlas", "daily-soak", "--output", str(output)],
                                 cwd=root, capture_output=True, text=True, check=False)
            self.assertEqual(one.returncode, 0, one.stderr)
            day = json.loads(one.stdout)["date"]
            summary = subprocess.run([sys.executable, "-m", "atlas", "soak-report", "--output", str(output),
                                      "--start", day, "--days", "1"], cwd=root,
                                     capture_output=True, text=True, check=False)
            self.assertEqual(summary.returncode, 0, summary.stderr)
            self.assertTrue(json.loads(summary.stdout)["complete"])


if __name__ == "__main__":
    unittest.main()
