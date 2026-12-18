# First executable slice: operator guide

Status: locally tested with synthetic fixtures only. This is an engineering validation of the data → research → risk → paper ledger path. It is single-instrument, daily-bar, long-only and paper-only. It contains no broker adapter or live mode. Python 3.12+ and the standard library are sufficient; this host ran the tests with Python 3.15.

For a complete synthetic run, use `python3 -m atlas demo --output data/my-demo`, then `python3 -m atlas verify-demo --output data/my-demo`. The first command requires an empty/new output directory and writes `report.json`, snapshots, a paper policy, and a SQLite ledger. The second checks the saved artifacts against the current code. See the [model card](MODEL_CARD.md) for the signal and evaluation limits.

## Inputs and trust

`import-csv` requires an EOD CSV whose header is exactly:

```text
instrument_id,session,open_at,close_at,available_at,open,high,low,close,volume
```

Rows must be in ascending `YYYY-MM-DD` session order for one stable instrument ID. Timestamps require UTC offsets. `available_at` is when the entire row became usable for a decision, not the price's exchange time. OHLC are positive decimals; volume is a nonnegative integer. The importer validates row order, timestamps and OHLC bounds, then stores raw CSV, canonical bars and a checksum manifest in a content-addressed directory. It does not infer an exchange calendar. Simple actions can be supplied separately for research; see [Study guide](STUDY.md). Source metadata is a JSON file containing exactly the following required fields (other fields are currently ignored):

```json
{
  "source_name": "provider-or-fixture-name",
  "license_reference": "contract-or-synthetic-fixture-reference",
  "permitted_non_display": true,
  "synthetic": true,
  "instrument_id": "TEST",
  "venue": "TEST",
  "currency": "INR"
}
```

The importer rejects a missing or false non-display permission declaration. This declaration is operator supplied and is **not** proof of rights; verify the actual license before using real data. `synthetic: true` must be used for generated fixtures. Keep the store and SQLite database in a private directory; the current slice does not encrypt them.

For non-synthetic paper orders, supply an explicit calendar CSV using `--calendar` and an action CSV using `--actions` (a header-only file is an explicit no-action declaration). The calendar has the header `session,open_at,close_at` and one ordered row for every expected session within the imported date range. The importer rejects a missing session or a time mismatch and binds both files' checksums to the snapshot. Without them, non-synthetic studies remain engineering validation and the risk gate abstains from paper submission. This validates against supplied files; it does not establish that they are complete or official.

## Research commands

From the repository root:

```bash
python3 -m atlas import-csv --csv /path/to/bars.csv --source /path/to/source.json --store /private/atlas/snapshots
python3 -m atlas backtest --store /private/atlas/snapshots --snapshot SNAPSHOT_ID --initial-cash 10000 --lookback 2 --fees-bps 10 --slippage-bps 5
```

The first command returns a snapshot hash. Replace `SNAPSHOT_ID` with it. `initial-cash` and the example policy values are illustrative, never an account default. The backtest buys at a later session's open only when both close prices needed for the prior momentum signal were available before that open. It reports a buy-and-hold benchmark, fees/slippage, turnover, drawdown, trades and limitations. It does not estimate statistical uncertainty or support an investment conclusion. The run ID binds the snapshot, configuration and code hash.

For supplied reference files, add `--calendar /path/to/calendar.csv --actions /path/to/actions.csv` to `import-csv`.

## Paper policy and commands

Create a JSON policy with explicit account values; the following is a **synthetic example only**:

```json
{
  "account_id": "TEST_ACCOUNT", "policy_version": "v1",
  "strategy_version": "single_instrument_price_momentum_v1", "instrument_id": "TEST",
  "mode": "paper", "starting_cash": "10000", "target_fraction": "0.3",
  "max_position_fraction": "0.5", "max_order_notional": "5000",
  "max_volume_participation": "0.1", "max_bar_age_seconds": 3600,
  "max_daily_loss_fraction": "0.2", "max_drawdown_fraction": "0.3",
  "fees_bps": "10", "slippage_bps": "5"
}
```

All policy fields are required; only `mode: paper` is accepted. A changed policy hash cannot silently update an existing account. `paper-submit` uses the current UTC clock and will abstain if the newest bar is stale or future-dated. It computes the latest signal and target quantity, runs the independent risk checks, and records an idempotent pending intent. `paper-reconcile` needs a newly imported snapshot with the same source metadata and a later bar whose data is available; it simulates a fill at that bar's open, or rejects a gap that exceeds cash. It never contacts a broker.

```bash
python3 -m atlas paper-submit --store /private/atlas/snapshots --snapshot SNAPSHOT_ID --policy /path/to/policy.json --db /private/atlas/paper.sqlite --lookback 2
python3 -m atlas paper-reconcile --store /private/atlas/snapshots --snapshot NEW_SNAPSHOT_ID --policy /path/to/policy.json --db /private/atlas/paper.sqlite
python3 -m atlas paper-status --db /private/atlas/paper.sqlite --account TEST_ACCOUNT
python3 -m atlas paper-stop --db /private/atlas/paper.sqlite --policy /path/to/policy.json
python3 -m atlas paper-backup --db /private/atlas/paper.sqlite --destination /private/backup/paper.sqlite
```

`paper-stop` persists, rejects pending paper intents, and blocks new orders. The slice intentionally has no automatic resume. The SQLite audit chain is checked at open; a mismatch blocks operation. The chain is only tamper-evident against accidental/local changes unless its root or backups are protected off-host. Backups must be copied to a secure independent location and restored/tested by the operator; the CLI only creates a consistent local copy.

## Failure and recovery

Invalid imports publish nothing. A paper submit that fails risk returns a reason code and audit event, with no order. Duplicate intent keys return the existing state. If source provenance or the decision bar changes between submit and reconcile, reconciliation stops for manual review. A missing future bar leaves an intent pending. After a crash, reopen the same SQLite file, inspect `paper-status`, and reconcile against an intact new snapshot. Do not delete the database or resubmit with a new account to clear uncertainty.

## Known limits and next gates

No official calendar source, broad corporate-action taxonomy, paper-account action accounting, delisted universe integrated into a portfolio backtest, multi-instrument portfolio simulation, exchange fees/taxes, spread/impact capacity model, walk-forward study, statistical interval, Parquet/DuckDB, PostgreSQL, role-based operator authentication, off-host audit anchor, encrypted backup, licensed feed, or broker integration exists yet. Separate point-in-time [universe intake](UNIVERSE.md) and a [multi-instrument panel check](PANEL.md) now exist. A single chronological study exists, and CI has not run remotely. The next implementation step is a permissioned dataset plus authoritative reference/calendar/action coverage, followed by a target runtime, dependency lock, and target-hardware restore test. See [Roadmap](ROADMAP.md).
