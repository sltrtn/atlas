# Requirements and open questions

Status: architecture baseline, 2026-12-14. `MUST` is required for the phase that introduces the capability; it does not imply current implementation.

## Functional requirements

| ID | Requirement | First phase | Acceptance evidence |
| --- | --- | --- | --- |
| R1 | Versioned instrument master, venue/calendar, corporate-action and source metadata | 1 | Point-in-time lookup and identity tests |
| R2 | Ingest licensed EOD bars with validation, quarantine, immutable raw artifact and corrected curated version | 1 | Duplicate, gap, price/volume, and correction fixtures |
| R3 | Reproducible chronological research, costs, benchmark, and immutable run manifest | 1 | Same inputs/code/config produce same results |
| R4 | Deterministic account policy and risk verdict for every intent | 1 | Reject/abstain tests for each configured limit |
| R5 | Paper ledger and reconciliation after restart | 1–2 | Crash/replay and duplicate-intent tests |
| R6 | Corporate, macro, news, event, document and graph ingestion with provenance | 3 | Source and event-time lineage tests |
| R7 | Specialist analytical workflows and critical challenge with grounded claims | 3 | Unsupported-claim and injection tests |
| R8 | Strategy registry, promotion gates and regime-aware selection | 2–3 | Approval/version and holdout audit tests |
| R9 | Portfolio construction using account constraints and exposure/cost models | 2 | Feasible/infeasible portfolio tests |
| R10 | Broker abstraction, execution monitoring, reconciliation and emergency stop | 4 | Sandbox and failure-injection evidence |
| R11 | Performance attribution, drift and controlled improvement | 2–4 | Recomputed metrics from immutable ledger |
| R12 | Dashboard, alerts, observability, backup and restore | 1 onward | Operator drill and restore evidence |

## Cross-cutting requirements

- All monetary amounts have currency and decimal precision; timestamps are UTC instants plus source market calendar context. No float for cash or quantity accounting.
- Each input has `observed_at`, `available_at`, source/version, license class, and quality state. `available_at <= decision_at` is enforced in simulations.
- Domain decisions are idempotent, versioned, traceable to data/config/code/strategy hashes, and fail closed on unknown state.
- Research must account for look-ahead, survivorship, corporate actions, data leakage, costs, liquidity, slippage, capacity, uncertainty, and realistic order timing.
- Resource budgets, API spending caps, retention, access roles, and operational service levels are configuration, not hidden constants.
- Errors are typed and logged with correlation IDs. Sensitive data is redacted. Auditable records are append-only or independently tamper-evident.

## Ambiguities to resolve before affected phases

| Question | Why it matters | Provisional assumption |
| --- | --- | --- |
| Which data provider and rights cover non-display research, storage, and paper simulation? | Dataset legality and completeness | Import only data with documented permission; no production feed chosen |
| Which account types, users, brokers, and venues? | Identity, tax, permissions, order semantics | Single-tenant paper system initially; no broker selected |
| Target trade horizon and bar frequency? | Data, costs, capacity, latency | Daily EOD research initially; no intraday SLA |
| Approved risk limits and suitability process? | Position and loss controls | No numeric limits inferred; policies required before orders |
| Corporate-action and delisted security coverage? | Valid historical results | Require point-in-time master before claims of validity |
| Who approves strategies and live mode, with what evidence? | Separation of duties | Human approval, version-bound, expiring, revocable |
| What are legal roles and deployment jurisdiction? | SEBI/exchange/broker obligations | Treat live trading as blocked until professional review |
| Recovery targets, retention, encryption/key custody? | Operational design | Specify and test before production deployment |
| Budget for data/AI/hosting? | Procurement and architecture | Zero paid dependency in initial slice |

India's retail API algo framework and exchange implementation details must be checked against the specific broker, client category and strategy before live use; the SEBI [2025 framework](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html) and [revised implementation timeline](https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1759232056254.pdf) are regulatory inputs, not a complete legal determination. NSE's [November 2026 circular](https://archives.nseindia.com/content/circulars/INSP77559.pdf) distinguishes broker-hosted strategies from a qualifying tech-savvy client's own static-IP-hosted algo. The intended user-independent product and dedicated laptop do not establish eligibility for the latter route.
