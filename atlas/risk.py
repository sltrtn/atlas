"""Independent deterministic paper risk gate. No broker imports or capabilities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
from typing import Any

from .core import AtlasError, Bar, canonical, decimal, digest


@dataclass(frozen=True)
class Policy:
    account_id: str
    policy_version: str
    strategy_version: str
    instrument_id: str
    starting_cash: Decimal
    target_fraction: Decimal
    max_position_fraction: Decimal
    max_order_notional: Decimal
    max_volume_participation: Decimal
    max_bar_age_seconds: int
    max_daily_loss_fraction: Decimal
    max_drawdown_fraction: Decimal
    fees_bps: Decimal
    slippage_bps: Decimal
    policy_hash: str


def load_policy(path: Path) -> Policy:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError(f"policy: {exc}") from exc
    if not isinstance(raw, dict):
        raise AtlasError("policy: JSON object required")
    required = {"account_id", "policy_version", "strategy_version", "instrument_id", "mode", "starting_cash",
                "target_fraction", "max_position_fraction", "max_order_notional", "max_volume_participation",
                "max_bar_age_seconds", "max_daily_loss_fraction", "max_drawdown_fraction", "fees_bps", "slippage_bps"}
    if set(raw) != required or raw["mode"] != "paper":
        raise AtlasError("policy: exact paper-mode schema required")
    for key in ("account_id", "policy_version", "strategy_version", "instrument_id"):
        if not isinstance(raw[key], str) or not raw[key].strip():
            raise AtlasError(f"policy: {key} required")
    if raw["strategy_version"] != "single_instrument_price_momentum_v1":
        raise AtlasError("policy: strategy version is not implemented")
    fractions = {key: decimal(raw[key], key, positive=True) for key in ("target_fraction", "max_position_fraction", "max_volume_participation", "max_daily_loss_fraction", "max_drawdown_fraction")}
    if any(value > 1 for value in fractions.values()) or fractions["target_fraction"] > fractions["max_position_fraction"]:
        raise AtlasError("policy: invalid fractions")
    age = raw["max_bar_age_seconds"]
    if not isinstance(age, int) or isinstance(age, bool) or age <= 0:
        raise AtlasError("policy: max_bar_age_seconds must be positive integer")
    fees = decimal(raw["fees_bps"], "fees_bps", nonnegative=True)
    slippage = decimal(raw["slippage_bps"], "slippage_bps", nonnegative=True)
    if fees + slippage >= 10000:
        raise AtlasError("policy: invalid cost rate")
    return Policy(
        raw["account_id"], raw["policy_version"], raw["strategy_version"], raw["instrument_id"],
        decimal(raw["starting_cash"], "starting_cash", positive=True),
        fractions["target_fraction"], fractions["max_position_fraction"],
        decimal(raw["max_order_notional"], "max_order_notional", positive=True),
        fractions["max_volume_participation"], age, fractions["max_daily_loss_fraction"],
        fractions["max_drawdown_fraction"], fees, slippage, digest(canonical(raw)),
    )


@dataclass(frozen=True)
class AccountState:
    cash: Decimal
    shares: int
    day_start_equity: Decimal
    peak_equity: Decimal
    stopped: bool
    pending: bool


@dataclass(frozen=True)
class Verdict:
    status: str
    reasons: tuple[str, ...]
    intent_hash: str
    policy_hash: str

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "reasons": list(self.reasons), "intent_hash": self.intent_hash, "policy_hash": self.policy_hash}


def evaluate(policy: Policy, state: AccountState, bar: Bar, *, side: str, quantity: int,
             now: datetime, intent_key: str, synthetic: bool, calendar_verified: bool) -> Verdict:
    intent_hash = digest(canonical({"account": policy.account_id, "strategy": policy.strategy_version,
                                    "bar": bar.as_dict(), "side": side, "quantity": quantity, "key": intent_key}))
    reject: list[str] = []
    abstain: list[str] = []
    if state.stopped:
        reject.append("EMERGENCY_STOP")
    if state.pending:
        reject.append("PENDING_ORDER")
    if bar.instrument_id != policy.instrument_id:
        reject.append("INSTRUMENT_NOT_ALLOWED")
    if side not in ("BUY", "SELL") or not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
        reject.append("INVALID_INTENT")
    age = now - bar.available_at
    if age < timedelta(0) or age > timedelta(seconds=policy.max_bar_age_seconds):
        abstain.append("STALE_OR_FUTURE_DATA")
    if not synthetic and not calendar_verified:
        abstain.append("CALENDAR_UNVERIFIED")
    equity = state.cash + Decimal(state.shares) * bar.close
    if equity <= 0:
        reject.append("NONPOSITIVE_EQUITY")
    if equity < state.day_start_equity * (1 - policy.max_daily_loss_fraction):
        reject.append("DAILY_LOSS_LIMIT")
    if equity < state.peak_equity * (1 - policy.max_drawdown_fraction):
        reject.append("DRAWDOWN_LIMIT")
    if side == "SELL" and quantity > state.shares:
        reject.append("SHORT_SELL_NOT_ALLOWED")
    notional = Decimal(quantity) * bar.close
    rate = (policy.fees_bps + policy.slippage_bps) / Decimal(10000)
    if notional > policy.max_order_notional:
        reject.append("ORDER_NOTIONAL_LIMIT")
    if side == "BUY" and notional * (1 + rate) > state.cash:
        reject.append("INSUFFICIENT_CASH")
    projected = state.shares + quantity if side == "BUY" else state.shares - quantity
    if equity > 0 and Decimal(projected) * bar.close > equity * policy.max_position_fraction:
        reject.append("POSITION_LIMIT")
    if Decimal(quantity) > Decimal(bar.volume) * policy.max_volume_participation:
        reject.append("LIQUIDITY_LIMIT")
    reasons = tuple(reject + abstain)
    status = "REJECT" if reject else "ABSTAIN" if abstain else "PASS"
    return Verdict(status, reasons, intent_hash, policy.policy_hash)
