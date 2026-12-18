"""Synthetic panel fixtures cover entrants, delistings and missing data."""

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
from atlas.data import FIELDS as BAR_FIELDS, import_csv
from atlas.panel import DECISION_FIELDS, build_panel, parse_decisions
from atlas.universe import FIELDS as EVENT_FIELDS, import_universe


class PanelTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = {"source_name": "synthetic-panel", "license_reference": "generated fixture",
                       "permitted_non_display": True, "synthetic": True, "venue": "SYNTH", "currency": "INR",
                       "coverage_start": "2026-01-05", "coverage_end": "2026-01-07",
                       "complete_history": True, "includes_delisted": True}
        (self.root / "universe-source.json").write_text(json.dumps(self.source))
        self.events = [
            {"event_id": "old_add", "instrument_id": "OLD", "effective_session": "2026-01-05",
             "available_at": "2026-01-04T10:00:00+00:00", "action": "ADD"},
            {"event_id": "new_add", "instrument_id": "NEW", "effective_session": "2026-01-06",
             "available_at": "2026-01-05T11:00:00+00:00", "action": "ADD"},
            {"event_id": "old_remove", "instrument_id": "OLD", "effective_session": "2026-01-07",
             "available_at": "2026-01-06T11:00:00+00:00", "action": "REMOVE"},
        ]
        self.decisions = [("2026-01-05", datetime(2026, 1, 5, 11, tzinfo=timezone.utc)),
                          ("2026-01-06", datetime(2026, 1, 6, 11, tzinfo=timezone.utc)),
                          ("2026-01-07", datetime(2026, 1, 7, 11, tzinfo=timezone.utc))]

    def fixture(self, *, late_new_sixth: bool = False, omit_new_sixth: bool = False):
        universe_path = self.root / "events.csv"
        with universe_path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=EVENT_FIELDS)
            writer.writeheader()
            writer.writerows(self.events)
        universe = import_universe(universe_path, self.root / "universe-source.json", self.root / "universes")
        snapshots = []
        for instrument, days in (("OLD", (5, 6)), ("NEW", (5, 7) if omit_new_sixth else (6, 7))):
            path = self.root / f"{instrument}.csv"
            source_path = self.root / f"{instrument}-source.json"
            source_path.write_text(json.dumps({key: self.source[key] for key in (
                "source_name", "license_reference", "permitted_non_display", "synthetic", "venue", "currency")}
                | {"instrument_id": instrument}))
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=BAR_FIELDS)
                writer.writeheader()
                for day in days:
                    opening = datetime(2026, 1, day, 3, 45, tzinfo=timezone.utc)
                    closing = opening + timedelta(hours=6, minutes=15)
                    available = closing + timedelta(minutes=5)
                    if late_new_sixth and instrument == "NEW" and day == 6:
                        available += timedelta(hours=2)
                    writer.writerow({"instrument_id": instrument, "session": opening.date().isoformat(),
                                     "open_at": opening.isoformat(), "close_at": closing.isoformat(),
                                     "available_at": available.isoformat(), "open": "100", "high": "102",
                                     "low": "99", "close": "101", "volume": "100000"})
            snapshots.append(import_csv(path, source_path, self.root / "snapshots"))
        return universe, snapshots

    def test_delisted_member_retained_and_entrant_not_backfilled(self) -> None:
        universe, snapshots = self.fixture()
        panel = build_panel(universe, snapshots, tuple(self.decisions))
        self.assertEqual([row["members"] for row in panel["rows"]],
                         [["OLD"], ["NEW", "OLD"], ["NEW"]])
        self.assertEqual(build_panel(universe, snapshots, tuple(self.decisions))["panel_id"], panel["panel_id"])

    def test_missing_and_late_bars_rejected(self) -> None:
        universe, snapshots = self.fixture(late_new_sixth=True)
        with self.assertRaisesRegex(AtlasError, "bar unavailable"):
            build_panel(universe, snapshots, tuple(self.decisions))
        universe, snapshots = self.fixture()
        with self.assertRaisesRegex(AtlasError, "missing snapshot"):
            build_panel(universe, snapshots[:1], tuple(self.decisions))
        universe, snapshots = self.fixture(omit_new_sixth=True)
        with self.assertRaisesRegex(AtlasError, "missing NEW bar"):
            build_panel(universe, snapshots, tuple(self.decisions))
        future_decisions = (("2026-01-05", datetime(2026, 1, 6, 11, tzinfo=timezone.utc)),
                            *self.decisions[1:])
        with self.assertRaisesRegex(AtlasError, "UTC session date"):
            build_panel(universe, snapshots, future_decisions)

    def test_decision_calendar_and_public_cli(self) -> None:
        universe, snapshots = self.fixture()
        path = self.root / "decisions.csv"
        with path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=DECISION_FIELDS)
            writer.writeheader()
            writer.writerows({"session": session, "decision_at": when.isoformat()}
                             for session, when in self.decisions)
        self.assertEqual(parse_decisions(path.read_bytes()), tuple(self.decisions))
        root = Path(__file__).resolve().parents[1]
        command = [sys.executable, "-m", "atlas", "panel-check",
                   "--universe-store", str(self.root / "universes"), "--universe", universe.universe_id,
                   "--snapshot-store", str(self.root / "snapshots"),
                   "--snapshot", snapshots[0].snapshot_id, "--snapshot", snapshots[1].snapshot_id,
                   "--decisions", str(path)]
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["constituent_observations"], 4)
        with path.open("a") as stream:
            stream.write("2026-01-07,2026-01-07T11:00:00+00:00\n")
        with self.assertRaisesRegex(AtlasError, "unique"):
            parse_decisions(path.read_bytes())


if __name__ == "__main__":
    unittest.main()
