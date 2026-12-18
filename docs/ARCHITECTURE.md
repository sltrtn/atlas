# Architecture

## Boundary map

The initial system is a modular Python monolith with independently testable ports. A scheduler invokes bounded jobs. The control plane stores identity, policy, strategy versions, audit events and order state. The analytical plane reads immutable snapshots. The execution plane accepts only signed, typed risk-approved intents. Network adapters sit at the edges.

```text
Licensed providers -> intake/validation -> immutable raw + curated snapshots
                                          |             |
                                          v             v
                                documents/events   research/features
                                          |             |
                                          v             v
                                    evidence graph -> hypotheses
                                                        |
                         strategy registry <- validation/backtest
                                  |                     |
                                  v                     v
                         portfolio proposal -> independent risk gate
                                                    |          |
                                              abstain/reject  approved intent
                                                                 |
                                                     paper ledger or execution gateway
                                                                 |
                                                    broker adapter -> reconciliation
                                                                 |
                                                    attribution + audit + alerts
```

No upstream AI or research module can import a broker adapter. In the current paper slice, proposal, risk evaluation and ledger insertion occur in one local transaction. A separate **synthetic** SQLite gateway now rechecks risk and models uncertain broker acknowledgement; there is still no portable live approval token or external broker route. The future execution gateway must accept only an `ApprovedIntent` produced by the risk service with policy/version binding and recheck expiry, mode, idempotency and account state immediately before dispatch. Broker reconciliation will read broker truth but never treat a timeout as proof that an order failed.

## Subsystem contracts

Each row is a logical module, initially in one process. A persistent port may later be implemented by a service without changing the domain contract. Common errors: `InvalidInput`, `Unavailable`, `Stale`, `PermissionDenied`, `Conflict`, `Incomplete`, and `Internal`; only deterministic transient failures are retryable. All outputs carry correlation ID and provenance. Sensitive fields are never logged.

| Module | Input → output | Failure/observability/security |
| --- | --- | --- |
| 1 Ingestion/validation | `ProviderEnvelope` → `DatasetVersion` or quarantine | Schema/license/quality rejection; counts, lag, checksums; scoped provider token |
| 2 Warehouse | versioned artifacts + metadata → as-of snapshot | Atomic publish, checksum failure, backup; lag/storage metrics; role-based writes |
| 3 News/events | documents → deduplicated `Event` + claims | Unverified/duplicate status; source lag; sandbox parsing |
| 4 Corporate/fundamental | filings/actions → point-in-time facts | Restatement/version handling; coverage metrics; source rights |
| 5 Macro/geopolitical | releases → time-aware indicators/events | Release-time revisions; lag; untrusted content isolation |
| 6 Knowledge graph/retrieval | sourced entities/edges → cited context | Missing provenance abstains; retrieval quality; access filtering |
| 7 Features/research | `SnapshotRef`, feature spec → feature set | Availability guard; lineage/missingness; deterministic compute |
| 8 Backtest/simulation | strategy + snapshot + cost model → `ResearchRun` | Invalid calendar/coverage rejects; benchmark and cost diagnostics; no broker token |
| 9 Registry/selection | validated runs + approval → eligible strategy version | Unapproved/incompatible abstains; promotion audit; signed approvals |
| 10 Portfolio | account state + signals + constraints → proposal | Infeasible abstains; exposure report; account scoping |
| 11 Risk | proposal + fresh state + policy → verdict/`ApprovedIntent` | Missing/stale state rejects; reason codes; independent policy authority |
| 12 Execution | approved intent → order state events | Idempotency/reconciliation; latency and rejects; isolated credential scope |
| 13 Attribution | immutable fills/marks → performance report | Missing marks flag incomplete; reconciliation metrics; read-only ledger |
| 14 Learning | attributed runs → change proposal | No automatic promotion; drift metrics; separate approval |
| 15 Dashboard/notifications | read models/events → reports/alerts | Alert delivery failure recorded; access control; no direct order route |
| 16 Security/operations | health/config/backup jobs → audit/restore evidence | Fail closed and alert; heartbeat/restore drills; least privilege |

## Storage and technology choices

- Python typed domain and adapters. Recommend a supported 3.12 or 3.13 runtime for the first build; verify binary wheel support before pinning. The observed host Python 3.15 has no pip and is not the deployment baseline.
- PostgreSQL is the preferred transactional control store once order/approval state exists: WAL, constraints, and recovery fit concurrent operational writes ([PostgreSQL reliability](https://www.postgresql.org/docs/current/wal-reliability.html)). For the smallest single-process slice, SQLite may hold metadata and paper ledger if transaction and backup tests pass; migration to PostgreSQL is a planned gate, not a silent swap.
- The target analytical store is immutable Parquet files plus manifests, with DuckDB for scans. The current dependency-free slice instead uses content-addressed raw CSV and normalized JSON with checksum verification. Do not use a shared DuckDB file as the multi-process order database. Its documented in-process concurrency model differs from a transactional server ([DuckDB concurrency](https://duckdb.org/docs/current/connect/concurrency)).
- NumPy/Polars are candidates for numerical/columnar work; first slice can use a small deterministic implementation. scikit-learn and LightGBM are later optional research dependencies after leakage controls. FastAPI/Pydantic are candidates for an operator API and validation layer after domain contracts stabilize. Docker Compose is optional for later packaging, not required on the laptop.
- Use schema migrations for control data, content-addressed manifests for snapshots, and an outbox/job table for durable side effects. Prefer scheduled single-worker jobs initially; queue/service split only after measured throughput or fault isolation requires it.

## Data flow invariants

1. Raw provider payload is stored with checksum and license metadata before normalization. Validation publishes a new curated version atomically; corrections never overwrite prior versions.
2. Research resolves an immutable snapshot and freezes code, configuration, calendar, cost model, strategy, seed, and as-of time into a run manifest.
3. A hypothesis can reference evidence but cannot set a risk verdict. Quantitative numbers are calculated by deterministic code.
4. Strategy promotion is bound to an exact artifact hash and expires/revokes on material change. Portfolio proposals use current account constraints.
5. Risk gate reads fresh account/market state, checks exposure/liquidity/loss/staleness/duplicates and emits reasoned verdict. Gateway rechecks mutable safety predicates.
6. Order, broker acknowledgment, fills, cancellations, and reconciliation are append-only events. The system treats uncertain external state as `UNKNOWN` and halts new submission until reconciled.

## Alternative assessment

| Option | Decision and trade-off |
| --- | --- |
| Modular monolith vs microservices | Start monolith to fit 8 GB RAM, HDD, and one operator; enforce ports for later split. |
| PostgreSQL vs SQLite | SQLite is a low-ops first-slice option; PostgreSQL is preferred for durable concurrent production control and PITR. |
| Parquet/DuckDB vs all-in-PostgreSQL | Separate analytical scans from order-state OLTP. Requires snapshot/manifests and backup of both stores. |
| OpenAlgo | Candidate broker adapter, not core. Review AGPL obligations, security and broker-specific behavior before adoption ([project](https://github.com/marketcalls/openalgo), [license statement](https://openalgo.in/download)). |
| Qlib | Candidate research reference, but broad dependencies/format and security review make direct adoption premature ([repository](https://github.com/microsoft/qlib), [license](https://github.com/microsoft/qlib/blob/main/LICENSE)). |
| TradingAgents | Research workflow inspiration only; agent outputs cannot bypass source or risk gates ([repository](https://github.com/TauricResearch/TradingAgents), [license](https://github.com/TauricResearch/TradingAgents/blob/main/LICENSE)). |
| OpenBB | Possible data adapter patterns; provider terms and current code license need version-specific review ([repository/license](https://github.com/openbq-org/OpenBB/blob/main/LICENSE)). |
| VectorBT | Optional rapid baseline exploration; its Commons Clause license and version-specific Python requirements need review before integration ([license](https://github.com/polakowo/vectorbt/blob/master/LICENSE.md), [package metadata](https://github.com/polakowo/vectorbt/blob/master/pyproject.toml)). |
| LEAN | Strong backtest/live reference but .NET/Python stack and operational weight are high for first laptop slice ([repository](https://github.com/QuantConnect/Lean), [license](https://github.com/QuantConnect/Lean/blob/master/LICENSE)). |

No external project is adopted or integrated by these documents. License and maintenance facts must be rechecked against exact pinned versions during procurement.

## Required module delivery record

For each of the 16 modules above, the implementation PR must add a short module specification containing: owner and responsibility, versioned input/output schema with units and timestamps, configuration fields/default policy, failure and retry behavior, metrics/log fields and alert thresholds, permission/secret scope, automated contract and failure tests, operator procedure, and known limits. The table above fixes the boundary; those implementation details are created when a phase makes the module executable. A module is not marked complete because its interface exists alone.
