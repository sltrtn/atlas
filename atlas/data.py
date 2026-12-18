"""Licensed CSV intake and immutable, content-addressed snapshots."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from .actions import CorporateAction, parse_actions
from .core import AtlasError, Bar, bar_from_dict, canonical, digest

FIELDS = ("instrument_id", "session", "open_at", "close_at", "available_at", "open", "high", "low", "close", "volume")
CALENDAR_FIELDS = ("session", "open_at", "close_at")
MAX_CSV_BYTES = 20_000_000


@dataclass(frozen=True)
class Snapshot:
    snapshot_id: str
    manifest: dict[str, Any]
    bars: tuple[Bar, ...]
    actions: tuple[CorporateAction, ...] = ()


def _source(source: dict[str, Any]) -> dict[str, Any]:
    required = ("source_name", "license_reference", "permitted_non_display", "synthetic", "instrument_id", "venue", "currency")
    if not isinstance(source, dict):
        raise AtlasError("source: JSON object required")
    if not all(key in source for key in required):
        raise AtlasError("source: missing required rights or instrument metadata")
    if source["permitted_non_display"] is not True or not isinstance(source["synthetic"], bool):
        raise AtlasError("source: explicit non-display permission and synthetic flag required")
    for key in ("source_name", "license_reference", "instrument_id", "venue", "currency"):
        if not isinstance(source[key], str) or not source[key].strip():
            raise AtlasError(f"source: {key} required")
    return {key: source[key] for key in required}


def _parse(raw: bytes, instrument_id: str) -> tuple[Bar, ...]:
    if not raw or len(raw) > MAX_CSV_BYTES:
        raise AtlasError("CSV: empty or too large")
    try:
        reader = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise AtlasError("CSV: columns must match the documented schema and order")
        bars: list[Bar] = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise AtlasError("CSV: malformed row")
            bar = bar_from_dict(row)
            if bar.instrument_id != instrument_id:
                raise AtlasError("CSV: instrument differs from source metadata")
            if bars and (bar.session <= bars[-1].session or bar.open_at <= bars[-1].close_at):
                raise AtlasError("CSV: duplicate or out-of-order session")
            bars.append(bar)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise AtlasError("CSV: invalid encoding or structure") from exc
    if len(bars) < 2:
        raise AtlasError("CSV: at least two sessions required")
    return tuple(bars)


def _validate_calendar(raw: bytes, bars: tuple[Bar, ...]) -> None:
    if not raw or len(raw) > MAX_CSV_BYTES:
        raise AtlasError("calendar: empty or too large")
    try:
        reader = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(reader.fieldnames or ()) != CALENDAR_FIELDS:
            raise AtlasError("calendar: invalid columns")
        sessions: list[tuple[str, str, str]] = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise AtlasError("calendar: malformed row")
            session = row["session"]
            from datetime import date
            try:
                date.fromisoformat(session)
            except ValueError as exc:
                raise AtlasError("calendar: invalid session") from exc
            from .core import instant
            opening = instant(row["open_at"], "calendar.open_at")
            closing = instant(row["close_at"], "calendar.close_at")
            if opening >= closing or (sessions and session <= sessions[-1][0]):
                raise AtlasError("calendar: invalid ordering")
            sessions.append((session, opening.isoformat(), closing.isoformat()))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise AtlasError("calendar: invalid encoding or structure") from exc
    relevant = [item for item in sessions if bars[0].session <= item[0] <= bars[-1].session]
    actual = [(bar.session, bar.open_at.isoformat(), bar.close_at.isoformat()) for bar in bars]
    if relevant != actual:
        raise AtlasError("calendar: missing, extra, or mismatched market sessions")


def import_csv(csv_path: Path, source_path: Path, store: Path, *, calendar_path: Path | None = None,
               actions_path: Path | None = None) -> Snapshot:
    """Publish only fully valid, permissioned input. Invalid input never publishes."""
    try:
        source = _source(json.loads(source_path.read_text(encoding="utf-8")))
        raw = csv_path.read_bytes()
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError(f"input: {exc}") from exc
    bars = _parse(raw, source["instrument_id"])
    try:
        calendar_raw = calendar_path.read_bytes() if calendar_path else None
    except OSError as exc:
        raise AtlasError(f"calendar: {exc}") from exc
    if calendar_raw is not None:
        _validate_calendar(calendar_raw, bars)
    try:
        actions_raw = actions_path.read_bytes() if actions_path else None
    except OSError as exc:
        raise AtlasError(f"actions: {exc}") from exc
    actions = parse_actions(actions_raw, bars) if actions_raw is not None else ()
    actions_bytes = canonical([action.as_dict() for action in actions]) if actions_raw is not None else None
    rows = [bar.as_dict() for bar in bars]
    rows_bytes = canonical(rows)
    base = {
        "schema_version": 1,
        "source": source,
        "raw_sha256": digest(raw),
        "bars_sha256": digest(rows_bytes),
        "calendar_sha256": digest(calendar_raw) if calendar_raw is not None else None,
        "calendar_verified": calendar_raw is not None,
        "actions_supplied": actions_raw is not None,
        "actions_raw_sha256": digest(actions_raw) if actions_raw is not None else None,
        "actions_sha256": digest(actions_bytes) if actions_bytes is not None else None,
        "row_count": len(rows),
        "first_session": bars[0].session,
        "last_session": bars[-1].session,
        "limitations": (["single instrument"] +
                        (["only simple split/dividend actions modeled"] if actions_raw is not None
                         else ["corporate actions not supplied"]) +
                        ["no delisted-universe coverage", "engineering validation only"]),
    }
    snapshot_id = digest(canonical(base))
    manifest = {**base, "snapshot_id": snapshot_id}
    store.mkdir(parents=True, exist_ok=True)
    destination = store / snapshot_id
    if destination.exists():
        return load_snapshot(store, snapshot_id)
    temporary = Path(tempfile.mkdtemp(prefix=".atlas-", dir=store))
    try:
        (temporary / "raw.csv").write_bytes(raw)
        (temporary / "bars.json").write_bytes(rows_bytes)
        if calendar_raw is not None:
            (temporary / "calendar.csv").write_bytes(calendar_raw)
        if actions_raw is not None:
            (temporary / "actions.csv").write_bytes(actions_raw)
            (temporary / "actions.json").write_bytes(actions_bytes)
        (temporary / "manifest.json").write_bytes(canonical(manifest))
        os.replace(temporary, destination)
    except OSError as exc:
        raise AtlasError(f"snapshot publish failed: {exc}") from exc
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return Snapshot(snapshot_id, manifest, bars, actions)


def load_snapshot(store: Path, snapshot_id: str) -> Snapshot:
    if len(snapshot_id) != 64 or any(c not in "0123456789abcdef" for c in snapshot_id):
        raise AtlasError("snapshot_id: invalid hash")
    path = store / snapshot_id
    try:
        manifest = json.loads((path / "manifest.json").read_bytes())
        if not isinstance(manifest, dict):
            raise AtlasError("snapshot: invalid manifest structure")
        raw = (path / "raw.csv").read_bytes()
        rows_bytes = (path / "bars.json").read_bytes()
        rows = json.loads(rows_bytes)
        calendar_raw = (path / "calendar.csv").read_bytes() if manifest.get("calendar_verified") else None
        actions_raw = (path / "actions.csv").read_bytes() if manifest.get("actions_supplied") else None
        actions_bytes = (path / "actions.json").read_bytes() if manifest.get("actions_supplied") else None
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError("snapshot: missing or malformed artifact") from exc
    if not isinstance(rows, list):
        raise AtlasError("snapshot: invalid artifact structure")
    base = {key: value for key, value in manifest.items() if key != "snapshot_id"}
    if (manifest.get("snapshot_id") != snapshot_id or digest(canonical(base)) != snapshot_id
            or digest(raw) != manifest.get("raw_sha256") or digest(rows_bytes) != manifest.get("bars_sha256")
            or (digest(calendar_raw) if calendar_raw is not None else None) != manifest.get("calendar_sha256")
            or (digest(actions_raw) if actions_raw is not None else None) != manifest.get("actions_raw_sha256")
            or (digest(actions_bytes) if actions_bytes is not None else None) != manifest.get("actions_sha256")
            or canonical(rows) != rows_bytes):
        raise AtlasError("snapshot: checksum mismatch")
    source = _source(manifest["source"])
    bars = tuple(bar_from_dict(row) for row in rows)
    if calendar_raw is not None:
        _validate_calendar(calendar_raw, bars)
    actions = parse_actions(actions_raw, bars) if actions_raw is not None else ()
    if actions_bytes is not None and canonical([action.as_dict() for action in actions]) != actions_bytes:
        raise AtlasError("snapshot: action content mismatch")
    if len(bars) != manifest.get("row_count") or not bars or any(bar.instrument_id != source["instrument_id"] for bar in bars):
        raise AtlasError("snapshot: content mismatch")
    return Snapshot(snapshot_id, manifest, bars, actions)
