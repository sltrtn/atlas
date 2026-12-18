"""Deterministic, single-instrument daily momentum engineering baseline."""

from __future__ import annotations

from decimal import Decimal, ROUND_FLOOR
from pathlib import Path
from typing import Any

from .actions import CorporateAction
from .core import AtlasError, Bar, canonical, decimal, digest
from .data import Snapshot

TEN_THOUSAND = Decimal("10000")


def momentum_signal(closes: list[Decimal], lookback: int) -> bool:
    if lookback < 1 or len(closes) <= lookback:
        raise AtlasError("signal: insufficient history")
    return closes[-1] > closes[-1 - lookback]


def _adjusted_anchor(close: Decimal, anchor_session: str, decision_session: str,
                     actions: tuple[CorporateAction, ...]) -> Decimal:
    adjusted = close
    for action in actions:
        if action.kind == "SPLIT" and anchor_session < action.ex_session <= decision_session:
            adjusted = adjusted * Decimal(action.denominator) / Decimal(action.numerator)
    return adjusted


def point_in_time_momentum(bars: tuple[Bar, ...], lookback: int,
                           actions: tuple[CorporateAction, ...]) -> bool:
    if lookback < 1 or len(bars) <= lookback:
        raise AtlasError("signal: insufficient history")
    anchor = bars[-1 - lookback]
    decision = bars[-1]
    return decision.close > _adjusted_anchor(anchor.close, anchor.session, decision.session, actions)


def _split_shares(shares: int, action: CorporateAction) -> int:
    result = shares * action.numerator
    if result % action.denominator:
        raise AtlasError("split: fractional entitlement needs cash-in-lieu data")
    return result // action.denominator


def _metrics(curve: list[Decimal], initial_cash: Decimal) -> dict[str, str]:
    high = initial_cash
    drawdown = Decimal(0)
    for equity in curve:
        high = max(high, equity)
        drawdown = max(drawdown, (high - equity) / high)
    return {
        "ending_equity": str(curve[-1]),
        "total_return": str(curve[-1] / initial_cash - 1),
        "max_drawdown": str(drawdown),
    }


def backtest(snapshot: Snapshot, *, initial_cash: str, lookback: int, fees_bps: str, slippage_bps: str,
             window_start: str | None = None, window_end: str | None = None) -> dict[str, Any]:
    cash0 = decimal(initial_cash, "initial_cash", positive=True)
    fees = decimal(fees_bps, "fees_bps", nonnegative=True)
    slippage = decimal(slippage_bps, "slippage_bps", nonnegative=True)
    if not isinstance(lookback, int) or isinstance(lookback, bool) or lookback < 1 or len(snapshot.bars) < lookback + 2:
        raise AtlasError("lookback: need at least lookback + 2 sessions")
    if fees + slippage >= TEN_THOUSAND:
        raise AtlasError("costs: combined rate must be below 10000 bps")
    bars = snapshot.bars
    sessions = [bar.session for bar in bars]
    if (window_start is not None and window_start not in sessions) or (window_end is not None and window_end not in sessions):
        raise AtlasError("window: start and end must be observed sessions")
    start_index = sessions.index(window_start) if window_start is not None else 0
    end_index = sessions.index(window_end) if window_end is not None else len(bars) - 1
    if end_index <= start_index:
        raise AtlasError("window: at least two ordered sessions required")
    rate = (fees + slippage) / TEN_THOUSAND
    cash, shares = cash0, 0
    receivable = Decimal(0)
    benchmark_receivable = Decimal(0)
    pending_dividends: list[tuple[str, Decimal, Decimal]] = []
    benchmark_cash = cash0
    benchmark_shares = 0
    curve: list[Decimal] = []
    benchmark_curve: list[Decimal] = []
    trades: list[dict[str, str | int]] = []
    skipped = 0
    skipped_no_liquidity = 0
    total_cost = Decimal(0)
    total_notional = Decimal(0)
    action_events: list[dict[str, str | int]] = []
    for index, bar in enumerate(bars):
        if index < start_index:
            continue
        if index > end_index:
            break
        for action in snapshot.actions:
            if action.ex_session != bar.session:
                continue
            if action.kind == "SPLIT":
                shares = _split_shares(shares, action)
                benchmark_shares = _split_shares(benchmark_shares, action)
                action_events.append({"action_id": action.action_id, "kind": "SPLIT", "session": bar.session,
                                      "strategy_shares": shares, "benchmark_shares": benchmark_shares})
            else:
                strategy_entitlement = Decimal(shares) * action.cash_per_share
                benchmark_entitlement = Decimal(benchmark_shares) * action.cash_per_share
                receivable += strategy_entitlement
                benchmark_receivable += benchmark_entitlement
                pending_dividends.append((action.pay_session, strategy_entitlement, benchmark_entitlement))
                action_events.append({"action_id": action.action_id, "kind": "DIVIDEND", "session": bar.session,
                                      "strategy_entitlement": str(strategy_entitlement),
                                      "benchmark_entitlement": str(benchmark_entitlement)})
        if index == start_index:
            benchmark_shares = int((benchmark_cash / (bar.open * (1 + rate))).to_integral_value(rounding=ROUND_FLOOR))
            benchmark_cash -= Decimal(benchmark_shares) * bar.open * (1 + rate)
        if index > lookback:
            prior = bars[index - 1]
            anchor = bars[index - 1 - lookback]
            if prior.available_at >= bar.open_at or anchor.available_at >= bar.open_at:
                skipped += 1
            elif prior.volume == 0:
                skipped_no_liquidity += 1
            else:
                signal = point_in_time_momentum(bars[:index], lookback, snapshot.actions)
                side = "BUY" if signal and shares == 0 else "SELL" if not signal and shares > 0 else None
                if side:
                    quantity = int((cash / (bar.open * (1 + rate))).to_integral_value(rounding=ROUND_FLOOR)) if side == "BUY" else shares
                    if quantity > 0:
                        notional = bar.open * quantity
                        cost = notional * rate
                        cash = cash - notional - cost if side == "BUY" else cash + notional - cost
                        shares = shares + quantity if side == "BUY" else shares - quantity
                        total_cost += cost
                        total_notional += notional
                        trades.append({"session": bar.session, "side": side, "quantity": quantity,
                                       "open_price": str(bar.open), "cost": str(cost), "decision_session": prior.session})
        remaining: list[tuple[str, Decimal, Decimal]] = []
        for pay_session, strategy_amount, benchmark_amount in pending_dividends:
            if pay_session <= bar.session:
                cash += strategy_amount
                benchmark_cash += benchmark_amount
                receivable -= strategy_amount
                benchmark_receivable -= benchmark_amount
            else:
                remaining.append((pay_session, strategy_amount, benchmark_amount))
        pending_dividends = remaining
        curve.append(cash + Decimal(shares) * bar.close + receivable)
        benchmark_curve.append(benchmark_cash + Decimal(benchmark_shares) * bar.close + benchmark_receivable)
    config = {"initial_cash": str(cash0), "lookback": lookback, "fees_bps": str(fees), "slippage_bps": str(slippage),
              "execution": "next_session_open", "benchmark": "first_window_session_buy_and_hold",
              "window_start": bars[start_index].session, "window_end": bars[end_index].session}
    code = b"".join((Path(__file__).with_name(name).read_bytes() for name in ("actions.py", "core.py", "data.py", "research.py")))
    manifest = {"schema_version": 1, "snapshot_id": snapshot.snapshot_id, "config": config,
                "code_sha256": digest(code)}
    result = {
        "run_id": digest(canonical(manifest)), "manifest": manifest,
        "strategy": "single_instrument_price_momentum_v1",
        "strategy_metrics": _metrics(curve, cash0), "benchmark_metrics": _metrics(benchmark_curve, cash0),
        "fees_and_slippage": str(total_cost), "turnover_on_initial_capital": str(total_notional / cash0),
        "trade_count": len(trades), "skipped_stale_signals": skipped,
        "skipped_zero_prior_volume": skipped_no_liquidity, "trades": trades,
        "corporate_action_events": action_events,
        "ending_receivable": str(receivable), "benchmark_ending_receivable": str(benchmark_receivable),
        "actions_supplied": snapshot.manifest.get("actions_supplied", False),
        "uncertainty": "not estimated: limited single-instrument engineering validation",
        "limitations": snapshot.manifest["limitations"] + ["no learned parameters or out-of-sample claim", "daily open-fill approximation", "no liquidity or impact model"],
    }
    return result
