"""Point-in-time universe and failure fixtures; every instrument is synthetic."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from atlas.core import AtlasError
from atlas.universe import FIELDS, import_universe, load_universe


class UniverseTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = {"source_name": "synthetic-universe-test", "license_reference": "generated fixture",
                       "permitted_non_display": True, "synthetic": True, "venue": "TEST", "currency": "INR",
                       "coverage_start": "2026-01-01", "coverage_end": "2026-01-31",
                       "complete_history": True, "includes_delisted": True}
        self.rows = [
            {"event_id": "a1", "instrument_id": "OLD", "effective_session": "2026-01-01",
             "available_at": "2025-12-31T12:00:00+00:00", "action": "ADD"},
            {"event_id": "a2", "instrument_id": "NEW", "effective_session": "2026-01-10",
             "available_at": "2026-01-09T12:00:00+00:00", "action": "ADD"},
            {"event_id": "a3", "instrument_id": "OLD", "effective_session": "2026-01-20",
             "available_at": "2026-01-19T12:00:00+00:00", "action": "REMOVE"},
        ]
        self.csv_path = self.root / "universe.csv"
        self.source_path = self.root / "source.json"
        self.store = self.root / "store"

    def publish(self):
        self.source_path.write_text(json.dumps(self.source))
        with self.csv_path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)
        return import_universe(self.csv_path, self.source_path, self.store)

    @staticmethod
    def at(day: int) -> datetime:
        return datetime(2026, 1, day, 16, tzinfo=timezone.utc)

    def test_historical_delisting_and_future_entrant(self) -> None:
        universe = self.publish()
        self.assertEqual(universe.members_at("2026-01-05", self.at(5)), ("OLD",))
        self.assertEqual(universe.members_at("2026-01-15", self.at(15)), ("NEW", "OLD"))
        self.assertEqual(universe.members_at("2026-01-21", self.at(21)), ("NEW",))
        self.assertEqual(load_universe(self.store, universe.universe_id), universe)
        self.assertEqual(self.publish().universe_id, universe.universe_id)

    def test_late_membership_abstains_instead_of_leaking(self) -> None:
        self.rows[1]["available_at"] = "2026-01-12T12:00:00+00:00"
        universe = self.publish()
        with self.assertRaisesRegex(AtlasError, "unavailable"):
            universe.members_at("2026-01-10", self.at(10))
        self.assertEqual(universe.members_at("2026-01-13", self.at(13)), ("NEW", "OLD"))

    def test_coverage_and_rights_fail_closed(self) -> None:
        universe = self.publish()
        with self.assertRaisesRegex(AtlasError, "coverage"):
            universe.members_at("2026-02-01", self.at(21))
        with self.assertRaisesRegex(AtlasError, "timezone"):
            universe.members_at("2026-01-05", datetime(2026, 1, 5))
        self.source["includes_delisted"] = False
        with self.assertRaisesRegex(AtlasError, "coverage"):
            self.publish()

    def test_ambiguous_sequence_and_tamper_rejected(self) -> None:
        self.rows[2]["action"] = "ADD"
        with self.assertRaisesRegex(AtlasError, "sequence"):
            self.publish()
        self.rows[2]["action"] = "REMOVE"
        universe = self.publish()
        (self.store / universe.universe_id / "raw.csv").write_text("changed")
        with self.assertRaisesRegex(AtlasError, "checksum"):
            load_universe(self.store, universe.universe_id)

    def test_public_cli_import_and_historical_query(self) -> None:
        self.source_path.write_text(json.dumps(self.source))
        with self.csv_path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)
        root = Path(__file__).resolve().parents[1]
        imported = subprocess.run(
            [sys.executable, "-m", "atlas", "import-universe", "--csv", str(self.csv_path),
             "--source", str(self.source_path), "--store", str(self.store)],
            cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(imported.returncode, 0, imported.stderr)
        universe_id = json.loads(imported.stdout)["universe_id"]
        queried = subprocess.run(
            [sys.executable, "-m", "atlas", "universe-members", "--store", str(self.store),
             "--universe", universe_id, "--session", "2026-01-05",
             "--decision-at", "2026-01-05T16:00:00+00:00"],
            cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(queried.returncode, 0, queried.stderr)
        self.assertEqual(json.loads(queried.stdout)["members"], ["OLD"])


if __name__ == "__main__":
    unittest.main()
