# Phased implementation roadmap

Each phase is an independently reviewable vertical increment. Durations are deliberately absent until team size, data rights and operating budget are known. No phase implies approval to spend or to trade live.

## Phase 0 — Architecture baseline (current)

**Dependencies:** none. **Deliverables:** requirements, boundaries, contracts, source/regulatory risks, development instructions and status record. **Acceptance:** all requested documents exist, link consistently, and accurately distinguish proposal from implementation. **Exit decision:** choose first-slice data rights and runtime environment.

## Phase 1 — Smallest end-to-end paper-only slice

**Dependencies:** permissioned EOD dataset, source usage terms, Python runtime/lockfile, exchange calendar, explicit paper policy fixture.

**Current status:** the synthetic engineering path is runnable through `atlas demo`/`verify-demo`; a second `study-demo`/`verify-study` path exercises supplied-calendar checks, simple split/dividend research accounting, chronological windows and cost stress. CSV import, risk gate, paper ledger, audit, backup and local tests exist. A permissioned dataset, authoritative calendar/action coverage, target runtime/lock, and target-hardware verification remain before Phase 1 acceptance can be claimed.

1. Create package layout (`domain`, `data`, `research`, `risk`, `paper`, `adapters`, `ops`) and typed config; CI, structured logging, migrations and audit event store.
2. Implement one EOD import adapter for a documented, permissioned file format; raw checksum, validation/quarantine, instrument identity and as-of snapshot manifest. Include action handling or explicitly constrained window.
3. Implement deterministic daily momentum baseline and passive benchmark, next-session simulated execution, configurable fees/slippage, chronological split, immutable run manifest and concise report with uncertainty/limitations.
4. Implement account-specific paper policy, risk verdict and idempotent paper ledger. Add restart reconciliation against the ledger, persistent emergency stop and operator report. No broker credentials or network order code.

**Acceptance:** a clean setup reproduces the same run from the same manifest; intentionally bad/stale/unlicensed bars and unavailable-at-time facts are rejected; a proposed order cannot reach the paper ledger without a passing risk verdict; duplicate/restart paths produce one logical intent; cash, positions and metrics reconcile; report includes benchmark, costs, drawdown, turnover and data limitations; tests and restore procedure pass on the target class of hardware. If genuine point-in-time coverage is insufficient, label the result an engineering validation, not a trading backtest.

## Phase 2 — Research and portfolio validity

**Dependencies:** Phase 1 stable snapshots and ledger. Point-in-time universe intake and a multi-instrument panel quality gate now exist as partial prerequisites. Expand corporate-action/delisting outcome coverage, add walk-forward and untouched out-of-sample protocol, strategy registry, portfolio constraints, capacity, attribution and paper monitoring. Add PostgreSQL if needed for concurrent operational state. **Acceptance:** research gates and approval versions are auditable; known leakage/cost fixtures fail; at least one baseline and passive benchmark compare under identical assumptions; paper drift and attribution recompute from the ledger.

## Phase 3 — Evidence intelligence

**Dependencies:** provenance store and stable quantitative validation. Add licensed documents, corporate/macro/news ingestion, event deduplication, entity graph/retrieval, source-backed AI workflows, spend controls and adversarial evaluation. **Acceptance:** every material claim has source/time or is marked inference; repeated reports collapse correctly; contradictory and injected documents trigger review/abstention; model swaps preserve contract; no AI output can alter risk or execute.

## Phase 4 — Controlled broker integration

**Dependencies:** sustained paper evidence, approved data rights, current broker/exchange/regulatory review including hosting/client category, explicit user authorization for live capability and each strategy/account policy, operational recovery readiness. First implement a broker sandbox and shadow reconciliation; then separately gate any live rollout. **Acceptance:** broker contract tests cover timeout/unknown state, partial fills, cancellation, duplicate and restart; operator emergency stop and backup restore drills pass; audit/approval chain is complete. No real-money orders in development/testing.

## Phase 5 — Scale and continuous improvement

**Dependencies:** measured bottlenecks and safe operational history. Separate services only where isolation or capacity requires, add more asset classes with new calendars/instrument/risk rules, controlled model/strategy change proposals and regression gates. **Acceptance:** migration preserves audit and order invariants, resource/cost budgets, reproducible research, and rollback paths.

## Critical path and blockers

Data rights and point-in-time quality precede credible backtesting. Correct ledger and risk semantics precede paper autonomy. Paper reconciliation and regulatory/broker approval precede live. AI breadth is not on the critical path for the first working slice. Exact scope of intraday/derivatives, user roles, risk limits, provider and broker remain open; see [Requirements](REQUIREMENTS.md).

The detailed dependency and release gates are in the [production plan](PRODUCTION_PLAN.md).
