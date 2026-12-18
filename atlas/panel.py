"""Fail-closed binding of a historical universe to synchronized daily bars."""

from __future__ import annotations

import csv
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any, Sequence

from .core import AtlasError, canonical, digest, instant
from .data import Snapshot
from .universe import Universe

DECISION_FIELDS = ("session", "decision_at")
MAX_CSV_BYTES = 20_000_000


def parse_decisions(raw: bytes) -> tuple[tuple[str, datetime], ...]:
    if not raw or len(raw) > MAX_CSV_BYTES:
        raise AtlasError("panel: empty or oversized decision calendar")
    try:
        reader = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(reader.fieldnames or ()) != DECISION_FIELDS:
            raise AtlasError("panel: invalid decision columns")
        decisions: list[tuple[str, datetime]] = []
        from datetime import date
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise AtlasError("panel: malformed decision row")
            try:
                session = date.fromisoformat(row["session"])
            except ValueError as exc:
                raise AtlasError("panel: invalid decision session") from exc
            if session.isoformat() != row["session"] or (decisions and row["session"] <= decisions[-1][0]):
                raise AtlasError("panel: decisions must be unique and ordered")
            decisions.append((row["session"], instant(row["decision_at"], "decision_at")))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise AtlasError("panel: invalid decision CSV") from exc
    if len(decisions) < 2:
        raise AtlasError("panel: at least two decisions required")
    return tuple(decisions)


def build_panel(universe: Universe, snapshots: Sequence[Snapshot],
                decisions: tuple[tuple[str, datetime], ...]) -> dict[str, Any]:
    """Verify every selected constituent has an available, aligned session bar.

    This is a coverage gate. It neither simulates trades nor certifies the
    operator's completeness or data-rights declarations.
    """
    if not snapshots:
        raise AtlasError("panel: no instrument snapshots")
    source = universe.manifest["source"]
    universe_ids = {event.instrument_id for event in universe.events}
    by_instrument: dict[str, Snapshot] = {}
    bars_by_instrument = {}
    for snapshot in snapshots:
        metadata = snapshot.manifest["source"]
        instrument_id = metadata["instrument_id"]
        if instrument_id in by_instrument:
            raise AtlasError("panel: duplicate instrument snapshot")
        if instrument_id not in universe_ids:
            raise AtlasError("panel: snapshot instrument absent from universe")
        if any(metadata[key] != source[key] for key in ("venue", "currency", "synthetic")):
            raise AtlasError("panel: source venue, currency, or synthetic flag mismatch")
        if not metadata["synthetic"] and (not snapshot.manifest.get("calendar_verified")
                                          or not snapshot.manifest.get("actions_supplied")):
            raise AtlasError("panel: real-data snapshot needs calendar and action file")
        by_instrument[instrument_id] = snapshot
        bars_by_instrument[instrument_id] = {bar.session: bar for bar in snapshot.bars}
    if not decisions:
        raise AtlasError("panel: no decisions")
    rows: list[dict[str, Any]] = []
    previous_session = ""
    previous_time: datetime | None = None
    for session, decision_at in decisions:
        decision_at = instant(decision_at.isoformat(), "decision_at")
        if session <= previous_session or (previous_time is not None and decision_at <= previous_time):
            raise AtlasError("panel: decisions must advance in session and time")
        if decision_at.date().isoformat() != session:
            raise AtlasError("panel: decision must occur on its UTC session date")
        previous_session, previous_time = session, decision_at
        members = universe.members_at(session, decision_at)
        if not members:
            raise AtlasError("panel: empty eligible universe")
        missing = set(members) - set(by_instrument)
        if missing:
            raise AtlasError(f"panel: missing snapshot for {','.join(sorted(missing))}")
        selected_bars = []
        opening = closing = None
        for instrument_id in members:
            bar = bars_by_instrument[instrument_id].get(session)
            if bar is None:
                raise AtlasError(f"panel: missing {instrument_id} bar on {session}")
            if bar.available_at > decision_at:
                raise AtlasError(f"panel: {instrument_id} bar unavailable at decision")
            if opening is not None and (bar.open_at != opening or bar.close_at != closing):
                raise AtlasError("panel: mismatched session hours")
            opening, closing = bar.open_at, bar.close_at
            selected_bars.append({"instrument_id": instrument_id,
                                  "snapshot_id": by_instrument[instrument_id].snapshot_id,
                                  "bar": bar.as_dict()})
        rows.append({"session": session, "decision_at": decision_at.isoformat(),
                     "members": list(members), "bars": selected_bars})
    config = {"universe_id": universe.universe_id,
              "snapshot_ids": sorted(snapshot.snapshot_id for snapshot in snapshots),
              "decisions": [(session, when.isoformat()) for session, when in decisions]}
    code = b"".join(Path(__file__).with_name(name).read_bytes()
                    for name in ("actions.py", "core.py", "data.py", "universe.py", "panel.py"))
    manifest = {"schema_version": 1, "config": config, "code_sha256": digest(code)}
    return {"panel_id": digest(canonical({"manifest": manifest, "rows": rows})),
            "manifest": manifest, "rows": rows,
            "limitations": ["source rights and completeness are operator-attested",
                            "no portfolio simulation or order execution"]}
