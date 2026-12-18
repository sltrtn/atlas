"""Shared deterministic types and validation helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from typing import Any


class AtlasError(ValueError):
    """A typed, user-actionable validation or state error."""


def decimal(value: Any, field: str, *, positive: bool = False, nonnegative: bool = False) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise AtlasError(f"{field}: invalid decimal") from exc
    if not result.is_finite() or (positive and result <= 0) or (nonnegative and result < 0):
        raise AtlasError(f"{field}: out of range")
    return result


def instant(value: str, field: str) -> datetime:
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError) as exc:
        raise AtlasError(f"{field}: invalid timestamp") from exc
    if result.tzinfo is None:
        raise AtlasError(f"{field}: timezone required")
    return result.astimezone(timezone.utc)


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True)
class Bar:
    instrument_id: str
    session: str
    open_at: datetime
    close_at: datetime
    available_at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int

    def as_dict(self) -> dict[str, str | int]:
        return {
            "instrument_id": self.instrument_id,
            "session": self.session,
            "open_at": self.open_at.isoformat(),
            "close_at": self.close_at.isoformat(),
            "available_at": self.available_at.isoformat(),
            "open": str(self.open), "high": str(self.high),
            "low": str(self.low), "close": str(self.close), "volume": self.volume,
        }


def bar_from_dict(row: dict[str, Any]) -> Bar:
    from datetime import date
    try:
        session = date.fromisoformat(row["session"])
        volume = int(row["volume"])
    except (ValueError, KeyError, TypeError) as exc:
        raise AtlasError("bar: invalid session or volume") from exc
    if str(volume) != str(row["volume"]).strip() or volume < 0:
        raise AtlasError("bar: volume must be a nonnegative integer")
    instrument_id = str(row.get("instrument_id", "")).strip()
    if not instrument_id:
        raise AtlasError("bar: instrument_id required")
    result = Bar(
        instrument_id, session.isoformat(),
        instant(row["open_at"], "open_at"),
        instant(row["close_at"], "close_at"),
        instant(row["available_at"], "available_at"),
        decimal(row["open"], "open", positive=True),
        decimal(row["high"], "high", positive=True),
        decimal(row["low"], "low", positive=True),
        decimal(row["close"], "close", positive=True), volume,
    )
    if not result.open_at < result.close_at <= result.available_at:
        raise AtlasError("bar: invalid time ordering")
    if min(result.open, result.close) < result.low or max(result.open, result.close) > result.high:
        raise AtlasError("bar: inconsistent OHLC")
    if result.open_at.date() != session and result.close_at.date() != session:
        raise AtlasError("bar: session date does not match timestamps")
    return result
