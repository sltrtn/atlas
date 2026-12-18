"""Daily synthetic reliability soak. No market feed or broker connection."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .core import AtlasError
from .gateway_demo import run_gateway_demo, verify_gateway_demo

IST = ZoneInfo("Asia/Kolkata")


def daily_soak(output: Path, *, now: datetime | None = None) -> dict[str, Any]:
    instant = now or datetime.now(IST)
    if instant.tzinfo is None:
        raise AtlasError("soak: timezone-aware clock required")
    session = instant.astimezone(IST).date().isoformat()
    run_path = output / "runs" / session
    if run_path.exists():
        result = verify_gateway_demo(run_path)
        return {"date": session, "run": str(run_path.resolve()), "existing": True,
                "verified": result["verified"], "synthetic": True}
    run_gateway_demo(run_path)
    result = verify_gateway_demo(run_path)
    return {"date": session, "run": str(run_path.resolve()), "existing": False,
            "verified": result["verified"], "synthetic": True}


def soak_report(output: Path, *, start: date, days: int = 7) -> dict[str, Any]:
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 366:
        raise AtlasError("soak: days must be 1 to 366")
    runs: list[dict[str, Any]] = []
    for offset in range(days):
        session = (start + timedelta(days=offset)).isoformat()
        run_path = output / "runs" / session
        if not run_path.is_dir():
            runs.append({"date": session, "status": "MISSING"})
            continue
        try:
            result = verify_gateway_demo(run_path)
        except AtlasError as exc:
            runs.append({"date": session, "status": "FAILED", "reason": str(exc)})
            continue
        runs.append({"date": session, "status": "VERIFIED", "intent_key": result["intent_key"]})
    complete = all(run["status"] == "VERIFIED" for run in runs)
    return {"kind": "synthetic_reliability_soak", "synthetic": True,
            "start": start.isoformat(), "days": days, "complete": complete,
            "verified_days": sum(run["status"] == "VERIFIED" for run in runs), "runs": runs,
            "limitations": ["each day repeats an isolated synthetic fixture",
                            "no market feed, persistent portfolio or actual broker state"]}
