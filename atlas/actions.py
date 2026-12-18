"""Point-in-time corporate-action contracts for the research simulator."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import StringIO
from typing import Any

from .core import AtlasError, Bar, decimal, instant

FIELDS = ("action_id", "instrument_id", "kind", "ex_session", "pay_session", "available_at",
          "numerator", "denominator", "cash_per_share")


@dataclass(frozen=True)
class CorporateAction:
    action_id: str
    instrument_id: str
    kind: str
    ex_session: str
    pay_session: str | None
    available_at: datetime
    numerator: int | None
    denominator: int | None
    cash_per_share: Decimal | None

    def as_dict(self) -> dict[str, str | int | None]:
        return {
            "action_id": self.action_id, "instrument_id": self.instrument_id,
            "kind": self.kind, "ex_session": self.ex_session,
            "pay_session": self.pay_session, "available_at": self.available_at.isoformat(),
            "numerator": self.numerator, "denominator": self.denominator,
            "cash_per_share": str(self.cash_per_share) if self.cash_per_share is not None else None,
        }


def action_from_dict(row: dict[str, Any]) -> CorporateAction:
    action_id = row.get("action_id")
    instrument_id = row.get("instrument_id")
    kind = row.get("kind")
    if not isinstance(action_id, str) or not action_id.strip() or not isinstance(instrument_id, str) or not instrument_id.strip():
        raise AtlasError("action: stable action_id and instrument_id required")
    if kind not in ("SPLIT", "DIVIDEND"):
        raise AtlasError("action: kind must be SPLIT or DIVIDEND")
    try:
        ex_session = date.fromisoformat(row["ex_session"]).isoformat()
        pay_session = date.fromisoformat(row["pay_session"]).isoformat() if row.get("pay_session") else None
    except (KeyError, ValueError, TypeError) as exc:
        raise AtlasError("action: invalid ex/pay session") from exc
    available_at = instant(row["available_at"], "action.available_at")
    if kind == "SPLIT":
        if pay_session is not None or row.get("cash_per_share") not in (None, ""):
            raise AtlasError("action: split cannot carry pay_session or cash")
        try:
            numerator = int(row["numerator"])
            denominator = int(row["denominator"])
        except (KeyError, ValueError, TypeError) as exc:
            raise AtlasError("action: invalid split ratio") from exc
        if (str(numerator) != str(row["numerator"]).strip() or
                str(denominator) != str(row["denominator"]).strip() or
                numerator <= 0 or denominator <= 0):
            raise AtlasError("action: split ratio must be positive integers")
        return CorporateAction(action_id, instrument_id, kind, ex_session, None, available_at,
                               numerator, denominator, None)
    if pay_session is None or pay_session < ex_session or row.get("numerator") not in (None, "") or row.get("denominator") not in (None, ""):
        raise AtlasError("action: dividend requires pay_session and no ratio")
    cash = decimal(row.get("cash_per_share"), "cash_per_share", positive=True)
    return CorporateAction(action_id, instrument_id, kind, ex_session, pay_session, available_at,
                           None, None, cash)


def parse_actions(raw: bytes, bars: tuple[Bar, ...]) -> tuple[CorporateAction, ...]:
    if len(raw) > 20_000_000:
        raise AtlasError("actions: file too large")
    try:
        reader = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise AtlasError("actions: invalid columns")
        actions: list[CorporateAction] = []
        ids: set[str] = set()
        ex_sessions: set[str] = set()
        by_session = {bar.session: bar for bar in bars}
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise AtlasError("actions: malformed row")
            action = action_from_dict(row)
            if action.action_id in ids:
                raise AtlasError("actions: duplicate action_id")
            ids.add(action.action_id)
            if action.ex_session in ex_sessions:
                raise AtlasError("actions: simultaneous ex-session actions need an explicit entitlement basis")
            ex_sessions.add(action.ex_session)
            ex_bar = by_session.get(action.ex_session)
            if ex_bar is None or action.instrument_id != bars[0].instrument_id:
                raise AtlasError("actions: ex-session or instrument outside bar snapshot")
            if action.available_at >= ex_bar.open_at:
                raise AtlasError("actions: action unavailable before ex-session open")
            actions.append(action)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise AtlasError("actions: invalid encoding or structure") from exc
    return tuple(sorted(actions, key=lambda action: (action.ex_session, action.action_id)))
