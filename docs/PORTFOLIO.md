# Multi-instrument portfolio research simulator

Status: **implemented and locally tested on synthetic fixtures**. This is a research backtest, not a trading authority or paper broker. It consumes the checksum-bound point-in-time universe, one immutable price snapshot per instrument, and an explicit ordered decision calendar through the [panel gate](PANEL.md). The operator must verify source rights, calendar completeness, corporate-action coverage, and delisting terms independently.

## Version 1 contract

The JSON configuration has exactly `initial_cash` (positive INR), `lookback_sessions` (positive integer), `top_n` (positive integer), `gross_fraction`, `max_name_fraction`, `max_volume_participation` (fractions in `(0,1]`), and nonnegative `fees_bps` and `slippage_bps` whose sum is below 10,000. There are no inferred account defaults. The simulator is long-only, whole-share, INR-only and NSE/BSE or synthetic venue as attested by the input artifacts. It ranks eligible members by split-adjusted close-to-close return over the declared lookback, holds only positive-ranked names, and decides after each day's bar becomes available. A target from session *t* can first trade at session *t+1* open. Names with insufficient point-in-time history are omitted; missing bars for an eligible historical window, missing marks for a held name, or a missing next open fail the run. No data available after a decision can influence that decision.

Targets share one cash pool. Sells execute before buys; each assumed fill is capped by the declared share of the **prior** session's volume. Buys cannot spend more than cash including costs. Target allocation per name is bounded by `max_name_fraction`; unused allocation remains cash. Price changes or constrained fills can make actual exposure exceed a target limit, so each close reports actual exposure and any above-target condition, and each unmet target is listed. The passive comparison buys an equal-weight cohort from the first decision's membership at the following open and holds it. Both paths pay the same explicit fee and slippage approximation. Each close records cash, shares, receivables, marked equity, cost, turnover and action events. A split changes share count before the ex-session open; a fractional entitlement requires cash-in-lieu data and fails. A dividend is receivable from the ex-session and becomes cash on its pay session. Missing prices or a removal/delisting without a usable mark or settlement fails closed; no last-price exit is fabricated.

The result binds universe ID, snapshot IDs, decision calendar, configuration and relevant code hashes. Verification recomputes the result from the immutable inputs and compares the complete report. Output includes the passive benchmark, cost and drawdown, but no return forecast or statistical claim. The cost model still omits exchange-specific taxes, spread, impact, price bands and rejected orders; volume caps alone do not prove fills. A production research conclusion requires licensed full-history data, official sessions and actions, delisting cash flows, stressed costs, walk-forward validation and uncertainty estimates. The existing synthetic strategy failed validation and this simulator does not promote it.

## Run and verify

The one-command fixture writes two synthetic instrument snapshots, a point-in-time universe, a dividend, decisions, configuration and a full report:

```bash
python3 -m atlas portfolio-demo --output data/my-portfolio
python3 -m atlas verify-portfolio-demo --output data/my-portfolio
```

For permissioned data, first import the universe and each instrument snapshot with the documented source/calendar/action files, then use:

```bash
python3 -m atlas portfolio-sim --universe-store UNIVERSE_STORE --universe UNIVERSE_ID --snapshot-store SNAPSHOT_STORE --snapshot FIRST_ID --snapshot SECOND_ID --decisions DECISIONS.csv --config portfolio-config.json --report portfolio-report.json
python3 -m atlas verify-portfolio --universe-store UNIVERSE_STORE --universe UNIVERSE_ID --snapshot-store SNAPSHOT_STORE --snapshot FIRST_ID --snapshot SECOND_ID --decisions DECISIONS.csv --config portfolio-config.json --report portfolio-report.json
```

Choose a new report path for each run; the command refuses to overwrite a prior result. The synthetic fixture's favourable return comes from deliberately rising generated prices and has no predictive meaning.

## Failure and recovery

Any mismatch in input hashes, rights declarations, decision availability, calendar alignment, cash/position accounting, or a held instrument's mark aborts the run before a report is published. Re-import corrected source data as a new immutable snapshot and rerun with a new report path; do not edit the prior artifact. No credentials or orders are present.
