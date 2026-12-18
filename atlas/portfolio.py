"""Point-in-time multi-instrument portfolio research, with no order capability."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_FLOOR
import json
from pathlib import Path
from typing import Any, Sequence

from .core import AtlasError, Bar, canonical, decimal, digest
from .data import Snapshot
from .panel import build_panel
from .universe import Universe

TEN_THOUSAND = Decimal(10000)


@dataclass(frozen=True)
class PortfolioConfig:
    initial_cash: Decimal
    lookback_sessions: int
    top_n: int
    gross_fraction: Decimal
    max_name_fraction: Decimal
    max_volume_participation: Decimal
    fees_bps: Decimal
    slippage_bps: Decimal

    def as_dict(self) -> dict[str, str | int]:
        return {"initial_cash": str(self.initial_cash), "lookback_sessions": self.lookback_sessions,
                "top_n": self.top_n, "gross_fraction": str(self.gross_fraction),
                "max_name_fraction": str(self.max_name_fraction),
                "max_volume_participation": str(self.max_volume_participation),
                "fees_bps": str(self.fees_bps), "slippage_bps": str(self.slippage_bps)}


def parse_config(raw: dict[str, Any]) -> PortfolioConfig:
    required = {"initial_cash", "lookback_sessions", "top_n", "gross_fraction", "max_name_fraction",
                "max_volume_participation", "fees_bps", "slippage_bps"}
    if not isinstance(raw, dict) or set(raw) != required:
        raise AtlasError("portfolio: exact configuration fields required")
    for key in ("lookback_sessions", "top_n"):
        if not isinstance(raw[key], int) or isinstance(raw[key], bool) or raw[key] < 1:
            raise AtlasError(f"portfolio: positive integer {key} required")
    fractions = {key: decimal(raw[key], key, positive=True) for key in
                 ("gross_fraction", "max_name_fraction", "max_volume_participation")}
    if any(value > 1 for value in fractions.values()):
        raise AtlasError("portfolio: fractions must not exceed one")
    fees = decimal(raw["fees_bps"], "fees_bps", nonnegative=True)
    slippage = decimal(raw["slippage_bps"], "slippage_bps", nonnegative=True)
    if fees + slippage >= TEN_THOUSAND:
        raise AtlasError("portfolio: combined costs too large")
    return PortfolioConfig(decimal(raw["initial_cash"], "initial_cash", positive=True),
                           raw["lookback_sessions"], raw["top_n"], fractions["gross_fraction"],
                           fractions["max_name_fraction"], fractions["max_volume_participation"],
                           fees, slippage)


def load_config(path: Path) -> PortfolioConfig:
    try:
        return parse_config(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError("portfolio: missing or malformed configuration") from exc


@dataclass
class _Account:
    cash: Decimal
    positions: dict[str, int] = field(default_factory=dict)
    receivable: Decimal = Decimal(0)
    pending_dividends: list[tuple[str, Decimal]] = field(default_factory=list)
    cost: Decimal = Decimal(0)
    notional: Decimal = Decimal(0)
    trades: list[dict[str, Any]] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)
    curve: list[dict[str, Any]] = field(default_factory=list)
    target_gaps: list[dict[str, Any]] = field(default_factory=list)


def _floor(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_FLOOR))


def _bar(bars: dict[str, dict[str, Bar]], instrument: str, session: str) -> Bar:
    bar = bars.get(instrument, {}).get(session)
    if bar is None:
        raise AtlasError(f"portfolio: missing mark or execution bar for {instrument} on {session}")
    return bar


def _apply_actions(account: _Account, snapshots: Sequence[Snapshot], session: str) -> None:
    for snapshot in snapshots:
        instrument = snapshot.manifest["source"]["instrument_id"]
        for action in snapshot.actions:
            if action.ex_session != session:
                continue
            held = account.positions.get(instrument, 0)
            if action.kind == "SPLIT":
                numerator = held * action.numerator
                if numerator % action.denominator:
                    raise AtlasError("portfolio: fractional split needs cash-in-lieu source")
                account.positions[instrument] = numerator // action.denominator
                account.actions.append({"session": session, "instrument_id": instrument,
                                        "action_id": action.action_id, "kind": "SPLIT",
                                        "shares_after": account.positions[instrument]})
            else:
                amount = Decimal(held) * action.cash_per_share
                account.receivable += amount
                account.pending_dividends.append((action.pay_session, amount))
                account.actions.append({"session": session, "instrument_id": instrument,
                                        "action_id": action.action_id, "kind": "DIVIDEND",
                                        "receivable": str(amount)})
    remaining = []
    for pay_session, amount in account.pending_dividends:
        if pay_session <= session:
            account.cash += amount
            account.receivable -= amount
        else:
            remaining.append((pay_session, amount))
    account.pending_dividends = remaining


def _price(account: _Account, bars: dict[str, dict[str, Bar]], session: str,
           decision_at, *, opening: bool) -> Decimal:
    equity = account.cash + account.receivable
    for instrument, shares in account.positions.items():
        if shares <= 0:
            continue
        bar = _bar(bars, instrument, session)
        if not opening and bar.available_at > decision_at:
            raise AtlasError(f"portfolio: held {instrument} mark unavailable at decision")
        equity += Decimal(shares) * (bar.open if opening else bar.close)
    return equity


def _rank(row: dict[str, Any], index: int, decisions: tuple[tuple[str, Any], ...],
          bars: dict[str, dict[str, Bar]], snapshots: dict[str, Snapshot],
          config: PortfolioConfig) -> tuple[dict[str, Decimal], int]:
    if index < config.lookback_sessions:
        return {}, 0
    anchor_session = decisions[index - config.lookback_sessions][0]
    session, decision_at = decisions[index]
    ranks = []
    missing_history = 0
    for instrument in row["members"]:
        current = _bar(bars, instrument, session)
        anchor = bars[instrument].get(anchor_session)
        if anchor is None:
            missing_history += 1
            continue
        if current.available_at > decision_at or anchor.available_at > decision_at:
            raise AtlasError("portfolio: signal input unavailable at decision")
        adjusted = anchor.close
        for action in snapshots[instrument].actions:
            if action.kind == "SPLIT" and anchor_session < action.ex_session <= session:
                if action.available_at > decision_at:
                    raise AtlasError("portfolio: split unavailable at decision")
                adjusted = adjusted * Decimal(action.denominator) / Decimal(action.numerator)
        score = current.close / adjusted - 1
        if score > 0:
            ranks.append((score, instrument))
    ranked = [instrument for _, instrument in sorted(ranks, key=lambda item: (-item[0], item[1]))[:config.top_n]]
    if not ranked:
        return {}, missing_history
    weight = min(config.max_name_fraction, config.gross_fraction / Decimal(len(ranked)))
    return {instrument: weight for instrument in ranked}, missing_history


def _trade(account: _Account, instrument: str, side: str, quantity: int, bar: Bar,
           session: str, decision_session: str, rate: Decimal) -> None:
    if quantity <= 0:
        return
    notional = Decimal(quantity) * bar.open
    cost = notional * rate
    held = account.positions.get(instrument, 0)
    if side == "BUY":
        if notional + cost > account.cash:
            raise AtlasError("portfolio: buy exceeds cash")
        account.cash -= notional + cost
        account.positions[instrument] = held + quantity
    else:
        if quantity > held:
            raise AtlasError("portfolio: sell exceeds holdings")
        account.cash += notional - cost
        account.positions[instrument] = held - quantity
    account.cost += cost
    account.notional += notional
    account.trades.append({"session": session, "decision_session": decision_session,
                           "instrument_id": instrument, "side": side, "quantity": quantity,
                           "open_price": str(bar.open), "cost": str(cost)})


def _rebalance(account: _Account, targets: dict[str, Decimal], session: str, prior_session: str,
               decision_at, bars: dict[str, dict[str, Bar]], config: PortfolioConfig) -> None:
    rate = (config.fees_bps + config.slippage_bps) / TEN_THOUSAND
    equity = _price(account, bars, session, decision_at, opening=True)
    desired: dict[str, int] = {}
    caps: dict[str, int] = {}
    for instrument in sorted(set(targets) | {key for key, qty in account.positions.items() if qty > 0}):
        current = _bar(bars, instrument, session)
        prior = _bar(bars, instrument, prior_session)
        if current.open_at <= prior.available_at or current.volume == 0:
            caps[instrument] = 0
        else:
            caps[instrument] = _floor(Decimal(prior.volume) * config.max_volume_participation)
        desired[instrument] = _floor(equity * targets.get(instrument, Decimal(0)) / current.open)
    for instrument in sorted(desired):
        quantity = min(max(0, account.positions.get(instrument, 0) - desired[instrument]), caps[instrument])
        _trade(account, instrument, "SELL", quantity, _bar(bars, instrument, session),
               session, prior_session, rate)
    for instrument in sorted(desired):
        bar = _bar(bars, instrument, session)
        affordable = _floor(account.cash / (bar.open * (1 + rate)))
        quantity = min(max(0, desired[instrument] - account.positions.get(instrument, 0)),
                       caps[instrument], affordable)
        _trade(account, instrument, "BUY", quantity, bar, session, prior_session, rate)
    for instrument in sorted(desired):
        actual = account.positions.get(instrument, 0)
        if actual != desired[instrument]:
            account.target_gaps.append({"session": session, "instrument_id": instrument,
                                        "desired_shares": desired[instrument], "actual_shares": actual,
                                        "prior_volume_cap_shares": caps[instrument]})


def _metrics(account: _Account, initial_cash: Decimal) -> dict[str, str | int]:
    high = initial_cash
    drawdown = Decimal(0)
    for point in account.curve:
        equity = Decimal(point["equity"])
        high = max(high, equity)
        drawdown = max(drawdown, (high - equity) / high)
    ending = Decimal(account.curve[-1]["equity"])
    return {"ending_equity": str(ending), "total_return": str(ending / initial_cash - 1),
            "max_drawdown": str(drawdown), "fees_and_slippage": str(account.cost),
            "turnover_on_initial_capital": str(account.notional / initial_cash),
            "trade_count": len(account.trades)}


def simulate(universe: Universe, snapshots: Sequence[Snapshot],
             decisions: tuple[tuple[str, Any], ...], config: PortfolioConfig) -> dict[str, Any]:
    if len(decisions) < config.lookback_sessions + 2:
        raise AtlasError("portfolio: need lookback plus two decision sessions")
    panel = build_panel(universe, snapshots, decisions)
    if universe.manifest["source"]["currency"] != "INR":
        raise AtlasError("portfolio: INR source required")
    snapshots_by_id = {snapshot.manifest["source"]["instrument_id"]: snapshot for snapshot in snapshots}
    bars = {instrument: {bar.session: bar for bar in snapshot.bars}
            for instrument, snapshot in snapshots_by_id.items()}
    strategy = _Account(config.initial_cash)
    benchmark = _Account(config.initial_cash)
    initial_members = panel["rows"][0]["members"]
    benchmark_weight = min(config.max_name_fraction, config.gross_fraction / Decimal(len(initial_members)))
    benchmark_targets = {instrument: benchmark_weight for instrument in initial_members}
    pending_targets: dict[str, Decimal] = {}
    missing_history = 0
    for index, row in enumerate(panel["rows"]):
        session, decision_at = decisions[index]
        _apply_actions(strategy, snapshots, session)
        _apply_actions(benchmark, snapshots, session)
        if index:
            prior_session = decisions[index - 1][0]
            _rebalance(strategy, pending_targets, session, prior_session, decision_at, bars, config)
            if index == 1:
                _rebalance(benchmark, benchmark_targets, session, prior_session, decision_at, bars, config)
        for account in (strategy, benchmark):
            equity = _price(account, bars, session, decision_at, opening=False)
            marked = {instrument: Decimal(quantity) * _bar(bars, instrument, session).close
                      for instrument, quantity in account.positions.items() if quantity > 0}
            gross_fraction = sum(marked.values(), Decimal(0)) / equity
            max_name_fraction = max(marked.values(), default=Decimal(0)) / equity
            account.curve.append({"session": session, "cash": str(account.cash),
                                  "receivable": str(account.receivable),
                                  "positions": {key: qty for key, qty in sorted(account.positions.items()) if qty > 0},
                                  "equity": str(equity), "gross_exposure_fraction": str(gross_fraction),
                                  "max_name_fraction": str(max_name_fraction),
                                  "above_target_limits": (gross_fraction > config.gross_fraction
                                                          or max_name_fraction > config.max_name_fraction)})
        pending_targets, missed = _rank(row, index, decisions, bars, snapshots_by_id, config)
        missing_history += missed
    code = b"".join(Path(__file__).with_name(name).read_bytes() for name in
                    ("actions.py", "core.py", "data.py", "universe.py", "panel.py", "portfolio.py"))
    manifest = {"schema_version": 1, "panel_id": panel["panel_id"], "config": config.as_dict(),
                "code_sha256": digest(code)}
    result = {"kind": "portfolio_research_v1", "manifest": manifest,
              "strategy": "top_positive_split_adjusted_momentum_v1",
              "strategy_metrics": _metrics(strategy, config.initial_cash),
              "benchmark": "initial_universe_equal_weight_buy_and_hold",
              "benchmark_metrics": _metrics(benchmark, config.initial_cash),
              "strategy_curve": strategy.curve, "benchmark_curve": benchmark.curve,
              "strategy_trades": strategy.trades, "benchmark_trades": benchmark.trades,
              "strategy_target_gaps": strategy.target_gaps, "benchmark_target_gaps": benchmark.target_gaps,
              "strategy_actions": strategy.actions, "benchmark_actions": benchmark.actions,
              "members_without_history": missing_history,
              "limitations": ["source rights, completeness and calendar are operator-attested",
                              "open fills and bps costs are approximations", "volume cap uses prior session volume",
                              "no exchange taxes, spread, impact, price bands or statistical uncertainty",
                              "missing delisting settlement or held mark stops the run"]}
    return {"run_id": digest(canonical(result)), **result}


def verify_report(report_path: Path, universe: Universe, snapshots: Sequence[Snapshot],
                  decisions: tuple[tuple[str, Any], ...], config: PortfolioConfig) -> dict[str, Any]:
    try:
        saved = json.loads(report_path.read_bytes())
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError("portfolio: missing or malformed report") from exc
    expected = simulate(universe, snapshots, decisions, config)
    if canonical(saved) != canonical(expected):
        raise AtlasError("portfolio: report does not match recomputation")
    return {"verified": True, "run_id": expected["run_id"], "panel_id": expected["manifest"]["panel_id"]}
