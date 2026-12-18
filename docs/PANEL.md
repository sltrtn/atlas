# Multi-instrument panel quality gate

`atlas/panel.py` binds a point-in-time [universe](UNIVERSE.md) to immutable per-instrument price snapshots and an explicit decision calendar. It emits a deterministic panel ID and the selected bar for every member on every decision session. It rejects missing constituents, missing or late bars, duplicate snapshots, venue/currency mismatch, inconsistent session hours, and decisions outside their UTC session date. Non-synthetic snapshots must carry verified calendar and supplied action files. The current command is a **coverage check**, not a portfolio backtest.

The decision CSV columns are `session,decision_at`, with ordered ISO dates and timezone-aware timestamps after each bar is available. For the initial Indian EOD scope, `decision_at` must be on the session's UTC date. The command requires at least two decisions:

```bash
python3 -m atlas panel-check \
  --universe-store data/universes --universe UNIVERSE_ID \
  --snapshot-store data/snapshots --snapshot FIRST_ID --snapshot SECOND_ID \
  --decisions decisions.csv
```

The output reports a panel ID, session range and constituent-observation count. Re-run the command from the same immutable source artifacts to recover or verify the result. The panel ID hashes exact code, manifest and selected bars. A source change creates a different ID. Because the CLI returns a summary rather than persisting all bars, the caller must retain the input IDs and decision CSV for recomputation.

This gate cannot establish that an operator's universe is genuinely complete, that a license permits use, or that action files cover every action. It checks only requested decision sessions; it does not detect omitted sessions from an untrusted decision calendar. A licensed exchange calendar and identifier master remain required before research claims. It has no risk or broker connection.
