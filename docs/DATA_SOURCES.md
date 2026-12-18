# Data sources and lineage

## Source policy

The system must record provider identity, contract/permission reference, permitted uses (display, non-display, storage, derived work, redistribution), retention, attribution, geography, update cadence and access method before ingesting production data. Do not treat a public URL or a broker login as a blanket research license. NSE's [data sharing and usage policy](https://betanseapi.nseindia.com/static/market-data/nse-data-policy) describes agreement-specific rights, including restrictions on redistribution; [historical/EOD products](https://betanseapi.nseindia.com/static/market-data/eod-historical-data-subscription) may be paid. The first slice requires a user-supplied or otherwise permissioned dataset with documented terms; no provider has been chosen.

## Candidate source classes

| Class | Candidate route | Checks before use |
| --- | --- | --- |
| Prices, volume, reference data | Licensed exchange/vendor/broker export | Contract, corporate-action basis, delisted coverage, latency, symbols, corrections |
| Corporate filings/actions | Exchange or company filing source with allowed use | Document rights, announcement time, restatements, entity mapping |
| Macro releases | RBI/MOSPI/official statistical releases where terms permit | Release calendar, vintage/revision, units, frequency |
| News and geopolitical reports | Contracted feed or publisher-permitted API | Copyright, source credibility, duplicates, correction and event time |
| Account and execution | Broker authorized API | Auth scope, order IDs, fills, snapshots, rate limits, sandbox, compliance |

## Ingestion protocol

1. Save encrypted or access-controlled raw response and metadata with checksum, provider request ID, retrieval time, and contract reference.
2. Parse into typed staging records. Reject invalid timestamps, identifiers, price bounds, negative volume, duplicate primary keys, impossible session dates, and unit mismatches. Quarantine rather than silently repair.
3. Reconcile against expected trading sessions and provider totals. Flag missing bars, stale feeds, outliers, split/dividend discontinuities, and cross-source disagreement. An outlier is a review flag, not an automatic deletion.
4. Publish immutable curated partitions and a manifest atomically. Corrections append a revision with supersession lineage; consumers pin a manifest.
5. Track both when a fact applied and when it became knowable. Reconstructed historical universes include delisted names and identifier changes.

Partition analytical data by market, instrument class, year and period as measured; do not create an explosion of tiny files. Raw and curated data have separate retention and access rules. A dataset with incomplete rights, provenance, or historical availability remains in exploratory quarantine and cannot support validated results.

## First-slice data contract

Minimum: instrument master with listing dates and venue; daily unadjusted OHLCV; corporate actions or an explicitly limited test window; official session calendar; source license metadata; immutable snapshot. If delisted coverage or actions are unavailable, label performance as a pipeline validation result, not an investable backtest. Synthetic fixtures are allowed for engineering tests but never represented as market evidence.

The current price importer accepts a declared-permission one-instrument CSV plus optional explicit session calendar and corporate-action CSVs. A separate [universe importer](UNIVERSE.md) records effective and available membership times, and the [panel gate](PANEL.md) checks bars for all selected constituents. These modules do not prove that calendar/action/universe histories are complete or that a real license declaration is legally sufficient. Non-synthetic paper submission and reconciliation require both calendar and action files. The built-in demos use generated data only; see [First slice guide](FIRST_SLICE.md) and [Study guide](STUDY.md).
