"""Chronological single-instrument parameter study with an untouched final window."""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
from typing import Any

from .core import AtlasError, canonical, decimal, digest
from .data import Snapshot, load_snapshot
from .research import backtest

REQUIRED = {"initial_cash", "lookbacks", "train_end", "validation_end", "test_end",
            "embargo_sessions", "fees_bps", "slippage_bps", "drawdown_penalty",
            "turnover_penalty", "validation_max_drawdown", "cost_stress_multiplier"}


def load_study_config(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AtlasError(f"study config: {exc}") from exc
    return validate_study_config(raw)


def validate_study_config(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != REQUIRED:
        raise AtlasError("study config: exact schema required")
    lookbacks = raw["lookbacks"]
    if (not isinstance(lookbacks, list) or not lookbacks or len(lookbacks) > 20 or
            any(not isinstance(item, int) or isinstance(item, bool) or item < 1 for item in lookbacks) or
            len(set(lookbacks)) != len(lookbacks)):
        raise AtlasError("study config: one to twenty unique positive lookbacks required")
    embargo = raw["embargo_sessions"]
    if not isinstance(embargo, int) or isinstance(embargo, bool) or embargo < 0:
        raise AtlasError("study config: embargo_sessions must be nonnegative integer")
    values = {key: decimal(raw[key], key, nonnegative=True)
              for key in ("fees_bps", "slippage_bps", "drawdown_penalty", "turnover_penalty",
                          "validation_max_drawdown", "cost_stress_multiplier")}
    if values["validation_max_drawdown"] > 1 or values["fees_bps"] + values["slippage_bps"] >= 10000:
        raise AtlasError("study config: costs or drawdown limit out of range")
    if values["drawdown_penalty"] == 0 and values["turnover_penalty"] == 0:
        raise AtlasError("study config: risk or turnover penalty required")
    if (values["cost_stress_multiplier"] <= 1 or values["cost_stress_multiplier"] > 10 or
            (values["fees_bps"] + values["slippage_bps"]) * values["cost_stress_multiplier"] >= 10000):
        raise AtlasError("study config: invalid cost stress multiplier")
    cash = decimal(raw["initial_cash"], "initial_cash", positive=True)
    for key in ("train_end", "validation_end", "test_end"):
        if not isinstance(raw[key], str):
            raise AtlasError(f"study config: {key} must be a session string")
    return {**raw, "initial_cash": str(cash), **{key: str(value) for key, value in values.items()}}


def _summary(result: dict[str, Any]) -> dict[str, Any]:
    return {"run_id": result["run_id"], "strategy_metrics": result["strategy_metrics"],
            "benchmark_metrics": result["benchmark_metrics"], "trade_count": result["trade_count"],
            "turnover_on_initial_capital": result["turnover_on_initial_capital"],
            "fees_and_slippage": result["fees_and_slippage"],
            "skipped_stale_signals": result["skipped_stale_signals"],
            "action_event_count": len(result["corporate_action_events"]),
            "ending_receivable": result["ending_receivable"]}


def _excess(result: dict[str, Any]) -> Decimal:
    return Decimal(result["strategy_metrics"]["total_return"]) - Decimal(result["benchmark_metrics"]["total_return"])


def run_study(snapshot: Snapshot, config: dict[str, Any]) -> dict[str, Any]:
    config = validate_study_config(config)
    sessions = [bar.session for bar in snapshot.bars]
    try:
        train_end = sessions.index(config["train_end"])
        validation_end = sessions.index(config["validation_end"])
        test_end = sessions.index(config["test_end"])
    except ValueError as exc:
        raise AtlasError("study: split dates must be observed sessions") from exc
    gap = config["embargo_sessions"]
    validation_start = train_end + 1 + gap
    test_start = validation_end + 1 + gap
    if (train_end < max(config["lookbacks"]) + 1 or
            validation_start + 1 > validation_end or
            test_start + 1 > test_end or test_end >= len(sessions)):
        raise AtlasError("study: windows too short or out of order")
    if not snapshot.manifest["source"]["synthetic"] and (
            not snapshot.manifest.get("calendar_verified") or not snapshot.manifest.get("actions_supplied")):
        raise AtlasError("study: non-synthetic data requires calendar and action declaration")
    if not snapshot.manifest["source"]["synthetic"] and Decimal(config["fees_bps"]) + Decimal(config["slippage_bps"]) == 0:
        raise AtlasError("study: non-synthetic evaluation requires nonzero configured costs")
    params = {key: config[key] for key in ("initial_cash", "fees_bps", "slippage_bps")}
    drawdown_penalty = Decimal(config["drawdown_penalty"])
    turnover_penalty = Decimal(config["turnover_penalty"])
    candidates: list[dict[str, Any]] = []
    for lookback in config["lookbacks"]:
        result = backtest(snapshot, lookback=lookback, window_start=sessions[0],
                          window_end=sessions[train_end], **params)
        score = (_excess(result)
                 - drawdown_penalty * Decimal(result["strategy_metrics"]["max_drawdown"])
                 - turnover_penalty * Decimal(result["turnover_on_initial_capital"]))
        candidates.append({"lookback": lookback, "score": str(score), "train": _summary(result)})
    chosen = max(candidates, key=lambda item: (Decimal(item["score"]), -item["lookback"]))
    selected = chosen["lookback"]
    validation = backtest(snapshot, lookback=selected, window_start=sessions[validation_start],
                          window_end=sessions[validation_end], **params)
    stressed_params = {**params,
                       "fees_bps": str(Decimal(params["fees_bps"]) * Decimal(config["cost_stress_multiplier"])),
                       "slippage_bps": str(Decimal(params["slippage_bps"]) * Decimal(config["cost_stress_multiplier"]))}
    validation_stress = backtest(snapshot, lookback=selected, window_start=sessions[validation_start],
                                 window_end=sessions[validation_end], **stressed_params)
    validation_excess = _excess(validation)
    validation_drawdown = Decimal(validation["strategy_metrics"]["max_drawdown"])
    passed = (validation_excess > 0 and _excess(validation_stress) > 0 and
              validation_drawdown <= Decimal(config["validation_max_drawdown"]))
    # A failed validation gate leaves the final holdout unopened.
    test = (backtest(snapshot, lookback=selected, window_start=sessions[test_start],
                     window_end=sessions[test_end], **params) if passed else None)
    test_stress = (backtest(snapshot, lookback=selected, window_start=sessions[test_start],
                            window_end=sessions[test_end], **stressed_params) if passed else None)
    code = b"".join(Path(__file__).with_name(name).read_bytes()
                    for name in ("actions.py", "core.py", "data.py", "research.py", "study.py"))
    manifest = {"schema_version": 1, "snapshot_id": snapshot.snapshot_id, "config": config,
                "code_sha256": digest(code), "windows": {
                    "train": [sessions[0], sessions[train_end]],
                    "validation": [sessions[validation_start], sessions[validation_end]],
                    "test": [sessions[test_start], sessions[test_end]],
                    "embargo_sessions": gap}}
    return {
        "study_id": digest(canonical(manifest)), "manifest": manifest,
        "selected_lookback": selected, "train_candidates": candidates,
        "data_provenance": {"synthetic": snapshot.manifest["source"]["synthetic"],
                            "calendar_verified": snapshot.manifest.get("calendar_verified", False),
                            "actions_supplied": snapshot.manifest.get("actions_supplied", False),
                            "action_ids": [action.action_id for action in snapshot.actions]},
        "validation": {**_summary(validation), "excess_return": str(validation_excess),
                       "passed_engineering_gate": passed},
        "validation_cost_stress": {**_summary(validation_stress), "excess_return": str(_excess(validation_stress))},
        "test": {**_summary(test), "excess_return": str(_excess(test))} if test else None,
        "test_cost_stress": {**_summary(test_stress), "excess_return": str(_excess(test_stress))} if test_stress else None,
        "holdout_state": "OPENED_BY_THIS_RUN" if passed else "SEALED_AFTER_FAILED_VALIDATION",
        "status": "VALIDATION_PASSED_ENGINEERING_ONLY" if passed else "VALIDATION_FAILED",
        "ready_for_live": False,
        "uncertainty": "not estimated; one holdout and parameter search cannot establish superiority",
        "limitations": ["single instrument", "window portfolios reset to cash at each boundary",
                        "no multiple-testing correction", "no capacity/impact model",
                        "repeated studies on the same test window contaminate the holdout"],
    }


def verify_study_report(report_path: Path, store: Path) -> dict[str, Any]:
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        manifest = report["manifest"]
        snapshot_id = manifest["snapshot_id"]
        config = validate_study_config(manifest["config"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise AtlasError("study verification: malformed report") from exc
    snapshot = load_snapshot(store, snapshot_id)
    recomputed = run_study(snapshot, config)
    if report != recomputed:
        raise AtlasError("study verification: report differs from recomputation")
    return {"verified": True, "study_id": report["study_id"],
            "snapshot_id": snapshot_id, "selected_lookback": report["selected_lookback"]}
