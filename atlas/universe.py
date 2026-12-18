"""Immutable, bitemporal instrument membership for research eligibility.

Effective session says when a membership changed; available_at says when the
source made that change knowable. This is an operator-attested artifact, not
an authoritative exchange instrument master.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from .core import AtlasError, canonical, digest, instant

FIELDS = ("event_id", "instrument_id", "effective_session", "available_at", "action")
MAX_BYTES = 20_000_000


@dataclass(frozen=True)
class MembershipEvent:
    event_id: str
    instrument_id: str
    effective_session: str
    available_at: datetime
    action: str

    def as_dict(self) -> dict[str, str]:
        return {"event_id": self.event_id, "instrument_id": self.instrument_id,
                "effective_session": self.effective_session,
                "available_at": self.available_at.isoformat(), "action": self.action}


@dataclass(frozen=True)
class Universe:
    universe_id: str
    manifest: dict[str, Any]
    events: tuple[MembershipEvent, ...]

    def members_at(self, session: str, decision_at: datetime) -> tuple[str, ...]:
        """Fail closed if an effective change was unavailable at the decision."""
        when = _date(session, "session")
        start = _date(self.manifest["source"]["coverage_start"], "coverage_start")
        end = _date(self.manifest["source"]["coverage_end"], "coverage_end")
        if when < start or when > end:
            raise AtlasError("universe: session outside attested coverage")
        if decision_at.tzinfo is None:
            raise AtlasError("universe: timezone-aware decision required")
        known_at = instant(decision_at.isoformat(), "decision_at")
        selected: set[str] = set()
        for event in self.events:
            if event.effective_session > session:
                continue
            if event.available_at > known_at:
                raise AtlasError("universe: effective membership event unavailable at decision")
            if event.action == "ADD":
                selected.add(event.instrument_id)
            else:
                selected.remove(event.instrument_id)
        return tuple(sorted(selected))


def _date(value: Any, field: str) -> date:
    try:
        result = date.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise AtlasError(f"universe: invalid {field}") from exc
    if result.isoformat() != value:
        raise AtlasError(f"universe: invalid {field}")
    return result


def _source(value: Any) -> dict[str, Any]:
    required = ("source_name", "license_reference", "permitted_non_display", "synthetic",
                "venue", "currency", "coverage_start", "coverage_end", "complete_history", "includes_delisted")
    if not isinstance(value, dict) or any(key not in value for key in required):
        raise AtlasError("universe: source rights and coverage declaration required")
    for key in ("source_name", "license_reference", "venue", "currency"):
        if not isinstance(value[key], str) or not value[key].strip():
            raise AtlasError(f"universe: {key} required")
    if (value["permitted_non_display"] is not True or not isinstance(value["synthetic"], bool)
            or value["complete_history"] is not True or value["includes_delisted"] is not True):
        raise AtlasError("universe: permission and complete delisted-inclusive coverage required")
    if _date(value["coverage_start"], "coverage_start") > _date(value["coverage_end"], "coverage_end"):
        raise AtlasError("universe: reversed coverage")
    return {key: value[key] for key in required}


def _parse(raw: bytes, source: dict[str, Any]) -> tuple[MembershipEvent, ...]:
    if not raw or len(raw) > MAX_BYTES:
        raise AtlasError("universe: empty or oversized CSV")
    try:
        reader = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise AtlasError("universe: invalid CSV columns")
        events: list[MembershipEvent] = []
        seen_ids: set[str] = set()
        seen_keys: set[tuple[str, str]] = set()
        active: set[str] = set()
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise AtlasError("universe: malformed CSV row")
            event_id = row["event_id"].strip()
            instrument = row["instrument_id"].strip()
            effective = _date(row["effective_session"], "effective_session").isoformat()
            action = row["action"]
            if not event_id or not instrument or action not in ("ADD", "REMOVE"):
                raise AtlasError("universe: invalid membership event")
            if not source["coverage_start"] <= effective <= source["coverage_end"]:
                raise AtlasError("universe: event outside attested coverage")
            key = (instrument, effective)
            if event_id in seen_ids or key in seen_keys:
                raise AtlasError("universe: duplicate or ambiguous membership event")
            event = MembershipEvent(event_id, instrument, effective,
                                    instant(row["available_at"], "available_at"), action)
            if events and (effective, instrument) <= (events[-1].effective_session, events[-1].instrument_id):
                raise AtlasError("universe: events must be ordered by effective session and instrument")
            if (action == "ADD") == (instrument in active):
                raise AtlasError("universe: invalid add/remove sequence")
            if action == "ADD":
                active.add(instrument)
            else:
                active.remove(instrument)
            events.append(event)
            seen_ids.add(event_id)
            seen_keys.add(key)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise AtlasError("universe: invalid CSV encoding or structure") from exc
    if not events:
        raise AtlasError("universe: at least one membership event required")
    return tuple(events)


def import_universe(csv_path: Path, source_path: Path, store: Path) -> Universe:
    """Publish a complete, permissioned event series atomically."""
    try:
        source = _source(json.loads(source_path.read_text(encoding="utf-8")))
        raw = csv_path.read_bytes()
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError("universe: missing or malformed input") from exc
    events = _parse(raw, source)
    events_bytes = canonical([event.as_dict() for event in events])
    base = {"schema_version": 1, "source": source, "raw_sha256": digest(raw),
            "events_sha256": digest(events_bytes), "event_count": len(events),
            "limitations": ["source coverage is operator-attested", "no symbol mapping or market data"]}
    universe_id = digest(canonical(base))
    manifest = {**base, "universe_id": universe_id}
    store.mkdir(parents=True, exist_ok=True)
    destination = store / universe_id
    if destination.exists():
        return load_universe(store, universe_id)
    temporary = Path(tempfile.mkdtemp(prefix=".atlas-universe-", dir=store))
    try:
        (temporary / "raw.csv").write_bytes(raw)
        (temporary / "events.json").write_bytes(events_bytes)
        (temporary / "manifest.json").write_bytes(canonical(manifest))
        os.replace(temporary, destination)
    except OSError as exc:
        raise AtlasError(f"universe: publish failed: {exc}") from exc
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return Universe(universe_id, manifest, events)


def load_universe(store: Path, universe_id: str) -> Universe:
    if len(universe_id) != 64 or any(char not in "0123456789abcdef" for char in universe_id):
        raise AtlasError("universe: invalid ID")
    path = store / universe_id
    try:
        manifest = json.loads((path / "manifest.json").read_bytes())
        raw = (path / "raw.csv").read_bytes()
        events_bytes = (path / "events.json").read_bytes()
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError("universe: missing or malformed artifact") from exc
    if not isinstance(manifest, dict):
        raise AtlasError("universe: invalid manifest")
    base = {key: value for key, value in manifest.items() if key != "universe_id"}
    if (manifest.get("universe_id") != universe_id or digest(canonical(base)) != universe_id
            or digest(raw) != manifest.get("raw_sha256")
            or digest(events_bytes) != manifest.get("events_sha256")):
        raise AtlasError("universe: checksum mismatch")
    source = _source(manifest["source"])
    events = _parse(raw, source)
    if (events_bytes != canonical([event.as_dict() for event in events])
            or manifest.get("event_count") != len(events)):
        raise AtlasError("universe: content mismatch")
    return Universe(universe_id, manifest, events)
