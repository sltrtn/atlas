"""Reproducible synthetic multi-stock research fixture and verifier."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

from .actions import FIELDS as ACTION_FIELDS
from .core import AtlasError, canonical
from .data import FIELDS as BAR_FIELDS, import_csv, load_snapshot
from .panel import DECISION_FIELDS, parse_decisions
from .portfolio import load_config, simulate, verify_report
from .universe import FIELDS as EVENT_FIELDS, import_universe, load_universe


def _write_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run_portfolio_demo(output: Path) -> dict[str, Any]:
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise AtlasError("portfolio demo: output directory must be empty")
    output.mkdir(parents=True, exist_ok=True)
    source = {"source_name": "generated-portfolio-demo", "license_reference": "synthetic fixture",
              "permitted_non_display": True, "synthetic": True, "venue": "SYNTH", "currency": "INR"}
    (output / "universe-source.json").write_bytes(canonical({**source, "coverage_start": "2026-01-05",
                                                               "coverage_end": "2026-01-09",
                                                               "complete_history": True, "includes_delisted": True}))
    _write_csv(output / "universe.csv", EVENT_FIELDS, [
        {"event_id": f"{instrument}-add", "instrument_id": instrument,
         "effective_session": "2026-01-05", "available_at": "2026-01-04T10:00:00+00:00", "action": "ADD"}
        for instrument in ("ALPHA", "BETA")])
    universe = import_universe(output / "universe.csv", output / "universe-source.json", output / "universes")
    snapshots = []
    for instrument, opens, closes in (
        ("ALPHA", ("10", "10", "11", "12", "13"), ("10", "11", "12", "13", "14")),
        ("BETA", ("10", "10", "10", "10", "10"), ("10", "10", "10", "10", "10")),
    ):
        (output / f"{instrument}-source.json").write_bytes(canonical({**source, "instrument_id": instrument}))
        rows = []
        for index, day in enumerate(range(5, 10)):
            opening = datetime(2026, 1, day, 3, 45, tzinfo=timezone.utc)
            closing = opening + timedelta(hours=6, minutes=15)
            rows.append({"instrument_id": instrument, "session": opening.date().isoformat(),
                         "open_at": opening.isoformat(), "close_at": closing.isoformat(),
                         "available_at": (closing + timedelta(minutes=5)).isoformat(),
                         "open": opens[index], "high": str(max(int(opens[index]), int(closes[index])) + 1),
                         "low": str(min(int(opens[index]), int(closes[index])) - 1),
                         "close": closes[index], "volume": "1000"})
        _write_csv(output / f"{instrument}.csv", BAR_FIELDS, rows)
        actions_path = None
        if instrument == "BETA":
            actions_path = output / "BETA-actions.csv"
            _write_csv(actions_path, ACTION_FIELDS, [{"action_id": "beta-dividend", "instrument_id": "BETA",
                                                     "kind": "DIVIDEND", "ex_session": "2026-01-08",
                                                     "pay_session": "2026-01-09", "available_at": "2026-01-07T10:05:00+00:00",
                                                     "numerator": "", "denominator": "", "cash_per_share": "0.2"}])
        snapshots.append(import_csv(output / f"{instrument}.csv", output / f"{instrument}-source.json",
                                    output / "snapshots", actions_path=actions_path))
    _write_csv(output / "decisions.csv", DECISION_FIELDS, [
        {"session": f"2026-01-{day:02d}", "decision_at": f"2026-01-{day:02d}T10:10:00+00:00"}
        for day in range(5, 10)])
    config = {"initial_cash": "1000", "lookback_sessions": 1, "top_n": 1,
              "gross_fraction": "0.5", "max_name_fraction": "0.5",
              "max_volume_participation": "0.1", "fees_bps": "10", "slippage_bps": "5"}
    (output / "portfolio-config.json").write_bytes(canonical(config))
    report = simulate(universe, snapshots, parse_decisions((output / "decisions.csv").read_bytes()),
                      load_config(output / "portfolio-config.json"))
    (output / "portfolio-report.json").write_bytes(canonical(report))
    (output / "input-ids.json").write_bytes(canonical({"universe_id": universe.universe_id,
                                                       "snapshot_ids": [item.snapshot_id for item in snapshots]}))
    return {"output": str(output.resolve()), "report": str((output / "portfolio-report.json").resolve()),
            "run_id": report["run_id"], "synthetic": True,
            "strategy_metrics": report["strategy_metrics"], "benchmark_metrics": report["benchmark_metrics"]}


def verify_portfolio_demo(output: Path) -> dict[str, Any]:
    try:
        ids = json.loads((output / "input-ids.json").read_bytes())
        universe = load_universe(output / "universes", ids["universe_id"])
        snapshots = [load_snapshot(output / "snapshots", item) for item in ids["snapshot_ids"]]
        decisions = parse_decisions((output / "decisions.csv").read_bytes())
        config = load_config(output / "portfolio-config.json")
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise AtlasError("portfolio demo: missing or malformed fixture") from exc
    if not universe.manifest["source"]["synthetic"] or any(not item.manifest["source"]["synthetic"] for item in snapshots):
        raise AtlasError("portfolio demo: non-synthetic fixture")
    result = verify_report(output / "portfolio-report.json", universe, snapshots, decisions, config)
    return {**result, "synthetic": True}
