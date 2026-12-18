# Working model card: daily price momentum v1

## Purpose and status

This is a runnable **engineering model**, not a validated investment strategy. It exercises a complete source → snapshot → deterministic signal → backtest/benchmark → risk decision → paper intent → later-bar settlement → report path. The built-in demo uses generated prices, a synthetic venue and account, and a simulated clock. The command is `python3 -m atlas demo --output data/my-demo` from the repository root. No real order is possible.

## Signal and assumptions

For one instrument and a fixed positive integer lookback `L`, the signal after session `t` is positive when `close[t] > split_adjusted_close[t-L]`. The adjustment uses only splits effective by `t`; it does not reach ahead to future splits. The backtest targets a long position when positive and cash otherwise. It evaluates the signal only if both required closes were available before the next session open. Orders are approximated as whole-share fills at that next open, with configured fee and slippage basis points charged on each trade. The benchmark buys whole shares at the first evaluation-window open and holds, with the same initial cash and entry cost. A stand-alone run uses operator-supplied `L`; the [study](STUDY.md) selects from a predeclared set using earlier windows only.

The paper path uses the newest available bar, an explicit account policy and target fraction. The deterministic risk gate checks data age, calendar and action declarations for non-synthetic data, cash, position and order limits, prior-session volume participation, daily loss, drawdown, pending intents and emergency stop. The paper ledger queues one idempotent intent and settles it only after a later imported bar is available. It rejects an intent crossing a corporate-action date for manual review. At the later open it rechecks cash, order notional, exposure, drawdown and stop status. EOD bars do not prove that an actual open fill was obtainable.

## Data and evaluation

Input is a declared-permission single-instrument EOD CSV with source metadata and optional explicit session calendar/action files. Snapshots retain raw and normalized files, checksums and source declaration. A supplied calendar is checked for missing or mismatched sessions; its provenance remains the operator's responsibility. Simple splits change holdings and older signal-price basis; declared cash dividends become receivables on ex date and cash on pay date. Same-day action combinations and fractional split entitlements are rejected. Delistings, identifier history, other actions, tax/venue fees and realistic market impact are not modeled. The output reports net return, maximum drawdown, turnover, trade count, configured costs and buy-and-hold comparison. The single chronological study adds train/validation/test windows and higher-cost sensitivity, but statistical uncertainty and out-of-sample superiority are **not established**. A synthetic result is never presented as market evidence.

## Safety and reproducibility

No broker credentials, network order calls, live mode, automatic strategy promotion or paid dependency exist. Paper policy values are explicit and version-hashed. A pending intent binds the decision bar and source; changes block reconciliation. SQLite uses schema versioning, unique intent keys, WAL, an audit hash chain and a consistent backup command. The research run ID binds the data snapshot, configuration and relevant code hash. The audit chain needs a protected off-host anchor before a production claim of tamper resistance.

## What constitutes a stronger model

Before investment use: permissioned and complete point-in-time data; an authoritative session calendar; corporate actions and delisted coverage; realistic costs/liquidity/capacity; chronological validation and untouched holdout; sustained live-timestamp paper behavior; independent reconciliation and restore drills. Those gates are in [Roadmap](ROADMAP.md). Better performance is an empirical result, not a design property.
