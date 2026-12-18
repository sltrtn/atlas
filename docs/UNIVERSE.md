# Point-in-time universe intake

`atlas/universe.py` stores an immutable event log for research eligibility. Each `ADD` or `REMOVE` has an effective session and an independent `available_at` timestamp. A decision sees only effective changes that were knowable at that time. A late published change causes an error for affected historical decisions, so a backtest cannot silently use revised membership. A delisted instrument remains in earlier membership queries.

## Input contract

`source.json` must declare `source_name`, `license_reference`, `permitted_non_display: true`, `synthetic`, `venue`, `currency`, ISO `coverage_start` and `coverage_end`, `complete_history: true`, and `includes_delisted: true`. These completeness and permission claims are **operator attestations**, not verified contracts. An unlicensed or incomplete source is rejected.

The UTF-8 CSV columns, in exact order, are `event_id,instrument_id,effective_session,available_at,action`. Dates use ISO `YYYY-MM-DD`, timestamps need an offset, and actions are `ADD` or `REMOVE`. Rows are ordered by effective session then stable instrument ID. The first event for each instrument must add it; repeated adds/removes and duplicate instrument/session pairs are rejected. A correction creates a new immutable import rather than modifying an existing one.

```bash
python3 -m atlas import-universe --csv universe.csv --source source.json --store data/universes
python3 -m atlas universe-members --store data/universes --universe ID --session 2026-01-15 --decision-at 2026-01-15T16:00:00+00:00
```

The output ID binds the source declaration, raw CSV and normalized events by SHA-256. Loading rechecks all hashes and reparses the event sequence. To recover, restore the complete ID directory from backup, then run `universe-members`; if verification fails, re-import from the original source and compare IDs. Never edit an existing artifact.

## Failure and trust limits

Missing rights/completeness declarations, malformed or ambiguous events, out-of-range sessions, late disclosures, and checksum mismatches fail closed. The module does not prove source rights or completeness, resolve symbol changes/ISINs, or supply prices or official sessions. The [panel gate](PANEL.md) binds membership to synchronized bars, and the [portfolio simulator](PORTFOLIO.md) tests aggregate cash and holdings on those bars; neither establishes that the operator's licensed source is complete. No broker or risk path reads this artifact yet.
