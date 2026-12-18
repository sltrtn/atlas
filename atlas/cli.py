"""Operator CLI. Intentionally contains no live-trading command or broker adapter."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3
import sys
from pathlib import Path

from .core import AtlasError
from .data import import_csv, load_snapshot
from .demo import run_demo, run_study_demo, verify_demo
from .gateway_demo import run_gateway_demo, verify_gateway_demo
from .paper import backup, connect, reconcile, status, stop, submit
from .panel import build_panel, parse_decisions
from .portfolio import load_config as load_portfolio_config, simulate as simulate_portfolio, verify_report as verify_portfolio
from .portfolio_demo import run_portfolio_demo, verify_portfolio_demo
from .research import backtest
from .risk import load_policy
from .soak import daily_soak, soak_report
from .study import load_study_config, run_study, verify_study_report
from .universe import import_universe, load_universe


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="atlas", description="ATLAS research and paper-only foundation")
    sub = p.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="run the complete synthetic paper workflow")
    demo.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify-demo", help="recompute and verify a synthetic paper report")
    verify.add_argument("--output", type=Path, required=True)
    gateway_demo = sub.add_parser("gateway-demo", help="run a synthetic risk-to-broker lifecycle")
    gateway_demo.add_argument("--output", type=Path, required=True)
    verify_gateway = sub.add_parser("verify-gateway-demo", help="verify a synthetic gateway report")
    verify_gateway.add_argument("--output", type=Path, required=True)
    soak = sub.add_parser("daily-soak", help="run or verify today's synthetic gateway check")
    soak.add_argument("--output", type=Path, required=True)
    soak_summary = sub.add_parser("soak-report", help="verify a dated synthetic reliability soak")
    soak_summary.add_argument("--output", type=Path, required=True)
    soak_summary.add_argument("--start", required=True, help="first Asia/Kolkata date, YYYY-MM-DD")
    soak_summary.add_argument("--days", type=int, default=7)
    study_demo = sub.add_parser("study-demo", help="run a synthetic corporate-action and chronological study")
    study_demo.add_argument("--output", type=Path, required=True)
    portfolio_demo = sub.add_parser("portfolio-demo", help="run a synthetic multi-stock research portfolio")
    portfolio_demo.add_argument("--output", type=Path, required=True)
    verify_portfolio_fixture = sub.add_parser("verify-portfolio-demo", help="recompute a synthetic portfolio report")
    verify_portfolio_fixture.add_argument("--output", type=Path, required=True)
    ingest = sub.add_parser("import-csv", help="validate and publish a permissioned EOD CSV")
    ingest.add_argument("--csv", type=Path, required=True)
    ingest.add_argument("--source", type=Path, required=True)
    ingest.add_argument("--store", type=Path, required=True)
    ingest.add_argument("--calendar", type=Path, help="explicit expected session schedule")
    ingest.add_argument("--actions", type=Path, help="point-in-time split/dividend CSV")
    research = sub.add_parser("backtest", help="run a deterministic momentum baseline")
    research.add_argument("--store", type=Path, required=True)
    research.add_argument("--snapshot", required=True)
    research.add_argument("--initial-cash", required=True)
    research.add_argument("--lookback", type=int, required=True)
    research.add_argument("--fees-bps", required=True)
    research.add_argument("--slippage-bps", required=True)
    study = sub.add_parser("study", help="run a chronological momentum parameter study")
    study.add_argument("--store", type=Path, required=True)
    study.add_argument("--snapshot", required=True)
    study.add_argument("--config", type=Path, required=True)
    study.add_argument("--output", type=Path, required=True)
    verify_study = sub.add_parser("verify-study", help="recompute a saved chronological study")
    verify_study.add_argument("--store", type=Path, required=True)
    verify_study.add_argument("--report", type=Path, required=True)
    universe = sub.add_parser("import-universe", help="publish point-in-time membership events")
    universe.add_argument("--csv", type=Path, required=True)
    universe.add_argument("--source", type=Path, required=True)
    universe.add_argument("--store", type=Path, required=True)
    members = sub.add_parser("universe-members", help="resolve membership at a decision time")
    members.add_argument("--store", type=Path, required=True)
    members.add_argument("--universe", required=True)
    members.add_argument("--session", required=True)
    members.add_argument("--decision-at", required=True, help="timezone-aware ISO 8601 timestamp")
    panel = sub.add_parser("panel-check", help="verify multi-instrument decision coverage")
    panel.add_argument("--universe-store", type=Path, required=True)
    panel.add_argument("--universe", required=True)
    panel.add_argument("--snapshot-store", type=Path, required=True)
    panel.add_argument("--snapshot", action="append", required=True)
    panel.add_argument("--decisions", type=Path, required=True)
    for name, help_text in (("portfolio-sim", "simulate a multi-instrument research portfolio"),
                            ("verify-portfolio", "recompute and verify a portfolio report")):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--universe-store", type=Path, required=True)
        command.add_argument("--universe", required=True)
        command.add_argument("--snapshot-store", type=Path, required=True)
        command.add_argument("--snapshot", action="append", required=True)
        command.add_argument("--decisions", type=Path, required=True)
        command.add_argument("--config", type=Path, required=True)
        command.add_argument("--report", type=Path, required=True)
    paper = sub.add_parser("paper-submit", help="risk-check and enqueue a paper intent")
    paper.add_argument("--store", type=Path, required=True)
    paper.add_argument("--snapshot", required=True)
    paper.add_argument("--policy", type=Path, required=True)
    paper.add_argument("--db", type=Path, required=True)
    paper.add_argument("--lookback", type=int, required=True)
    settle = sub.add_parser("paper-reconcile", help="settle pending paper intents on later imported bars")
    settle.add_argument("--store", type=Path, required=True)
    settle.add_argument("--snapshot", required=True)
    settle.add_argument("--policy", type=Path, required=True)
    settle.add_argument("--db", type=Path, required=True)
    summary = sub.add_parser("paper-status", help="inspect account and order state")
    summary.add_argument("--db", type=Path, required=True)
    summary.add_argument("--account", required=True)
    emergency = sub.add_parser("paper-stop", help="durably stop new paper submissions")
    emergency.add_argument("--policy", type=Path, required=True)
    emergency.add_argument("--db", type=Path, required=True)
    copy = sub.add_parser("paper-backup", help="make a consistent SQLite backup")
    copy.add_argument("--db", type=Path, required=True)
    copy.add_argument("--destination", type=Path, required=True)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "demo":
            result = run_demo(args.output)
        elif args.command == "verify-demo":
            result = verify_demo(args.output)
        elif args.command == "gateway-demo":
            result = run_gateway_demo(args.output)
        elif args.command == "verify-gateway-demo":
            result = verify_gateway_demo(args.output)
        elif args.command == "daily-soak":
            result = daily_soak(args.output)
        elif args.command == "soak-report":
            try:
                start = datetime.strptime(args.start, "%Y-%m-%d").date()
            except ValueError as exc:
                raise AtlasError("soak: start must be YYYY-MM-DD") from exc
            result = soak_report(args.output, start=start, days=args.days)
        elif args.command == "study-demo":
            result = run_study_demo(args.output)
        elif args.command == "portfolio-demo":
            result = run_portfolio_demo(args.output)
        elif args.command == "verify-portfolio-demo":
            result = verify_portfolio_demo(args.output)
        elif args.command == "import-csv":
            snapshot = import_csv(args.csv, args.source, args.store, calendar_path=args.calendar,
                                  actions_path=args.actions)
            result = {"snapshot_id": snapshot.snapshot_id, "rows": len(snapshot.bars),
                      "calendar_verified": snapshot.manifest["calendar_verified"],
                      "actions_supplied": snapshot.manifest["actions_supplied"],
                      "limitations": snapshot.manifest["limitations"]}
        elif args.command == "backtest":
            snapshot = load_snapshot(args.store, args.snapshot)
            result = backtest(snapshot, initial_cash=args.initial_cash, lookback=args.lookback,
                              fees_bps=args.fees_bps, slippage_bps=args.slippage_bps)
        elif args.command == "study":
            snapshot = load_snapshot(args.store, args.snapshot)
            result = run_study(snapshot, load_study_config(args.config))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            try:
                with args.output.open("xb") as stream:
                    stream.write(json.dumps(result, sort_keys=True, indent=2).encode("utf-8"))
            except FileExistsError as exc:
                raise AtlasError("study: output exists; choose a new report path") from exc
            result = {"study_id": result["study_id"], "report": str(args.output.resolve()),
                      "status": result["status"], "selected_lookback": result["selected_lookback"]}
        elif args.command == "verify-study":
            result = verify_study_report(args.report, args.store)
        elif args.command == "import-universe":
            universe = import_universe(args.csv, args.source, args.store)
            result = {"universe_id": universe.universe_id, "events": len(universe.events),
                      "coverage_start": universe.manifest["source"]["coverage_start"],
                      "coverage_end": universe.manifest["source"]["coverage_end"]}
        elif args.command == "universe-members":
            universe = load_universe(args.store, args.universe)
            from .core import instant
            selected = universe.members_at(args.session, instant(args.decision_at, "decision_at"))
            result = {"universe_id": universe.universe_id, "session": args.session,
                      "decision_at": args.decision_at, "members": selected}
        elif args.command == "panel-check":
            panel = build_panel(load_universe(args.universe_store, args.universe),
                                [load_snapshot(args.snapshot_store, snapshot_id) for snapshot_id in args.snapshot],
                                parse_decisions(args.decisions.read_bytes()))
            result = {"panel_id": panel["panel_id"], "sessions": len(panel["rows"]),
                      "first_session": panel["rows"][0]["session"],
                      "last_session": panel["rows"][-1]["session"],
                      "constituent_observations": sum(len(row["members"]) for row in panel["rows"]),
                      "limitations": panel["limitations"]}
        elif args.command in ("portfolio-sim", "verify-portfolio"):
            universe = load_universe(args.universe_store, args.universe)
            snapshots = [load_snapshot(args.snapshot_store, snapshot_id) for snapshot_id in args.snapshot]
            decisions = parse_decisions(args.decisions.read_bytes())
            config = load_portfolio_config(args.config)
            if args.command == "portfolio-sim":
                report = simulate_portfolio(universe, snapshots, decisions, config)
                args.report.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with args.report.open("xb") as stream:
                        stream.write(json.dumps(report, sort_keys=True, indent=2).encode("utf-8"))
                except FileExistsError as exc:
                    raise AtlasError("portfolio: report exists; choose a new path") from exc
                result = {"run_id": report["run_id"], "report": str(args.report.resolve()),
                          "strategy_metrics": report["strategy_metrics"],
                          "benchmark_metrics": report["benchmark_metrics"]}
            else:
                result = verify_portfolio(args.report, universe, snapshots, decisions, config)
        elif args.command in ("paper-submit", "paper-reconcile"):
            snapshot = load_snapshot(args.store, args.snapshot)
            policy = load_policy(args.policy)
            with closing(connect(args.db)) as con:
                if args.command == "paper-submit":
                    result = submit(con, snapshot, policy, lookback=args.lookback, now=datetime.now(timezone.utc))
                else:
                    result = {"settled": reconcile(con, snapshot, policy)}
        elif args.command == "paper-status":
            with closing(connect(args.db)) as con:
                result = status(con, args.account)
        elif args.command == "paper-stop":
            with closing(connect(args.db)) as con:
                stop(con, load_policy(args.policy))
                result = {"status": "STOPPED"}
        elif args.command == "paper-backup":
            with closing(connect(args.db)) as con:
                backup(con, args.destination)
                result = {"backup": str(args.destination)}
        else:
            raise AtlasError("unknown command")
        print(json.dumps(result, sort_keys=True, indent=2))
        return 2 if args.command == "soak-report" and not result["complete"] else 0
    except (AtlasError, sqlite3.Error, OSError) as exc:
        print(json.dumps({"level": "error", "error": str(exc), "command": args.command}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
