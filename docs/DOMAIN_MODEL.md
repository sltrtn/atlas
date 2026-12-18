# Domain model and interface contracts

These are target language-independent contracts; the first slice implements only a subset in `atlas/`. IDs are opaque stable strings or UUIDs. All instants are ISO 8601 UTC with nanosecond or microsecond precision chosen once; local exchange calendar and session ID are explicit. Money and prices use decimal with currency and instrument tick/lot rules; rates state their period and unit.

| Entity | Required fields and invariants |
| --- | --- |
| `Instrument` | stable `instrument_id`, venue, segment, currency, identifiers with effective intervals, tick/lot, listing/delisting interval; symbol is not identity |
| `SourceRecord` | provider, source URI/ID, license class, checksum, observed/available/ingested times, revision, raw artifact ref |
| `MarketBar` | instrument, interval/session, OHLCV, currency, source ref, adjustment basis, quality state; valid OHLC range and nonnegative volume |
| `CorporateAction` | type, ex/record/pay dates as applicable, announced/available times, terms, revision and source; never silently retro-adjust raw prices |
| `Fact` / `Event` | subject, predicate/type, value, effective/available times, source refs, uncertainty/verification state; duplicate cluster ID |
| `SnapshotRef` | immutable manifest ID, as-of cutoff, universe version, data/action/calendar versions, checksum and license scope |
| `FeatureSet` | feature spec/version, snapshot ref, availability rule, missingness and lineage |
| `Hypothesis` | thesis, evidence claims and counterevidence, time horizon, uncertainty, invalidation criteria; no invented confidence number |
| `StrategyVersion` | immutable code/config hash, intended universe/market regime, approvals, status and expiration |
| `ResearchRun` | strategy, snapshot, cost/slippage model, splits, code/config hashes, seed, trades/metrics/benchmark, warnings |
| `AccountPolicy` | account ID, mode, allowed instruments/venues, explicit exposure, sizing, liquidity, loss/drawdown, stale-data and order-rate limits, version |
| `PortfolioState` | positions, cash, reserved cash, open orders, marks, broker sync time, sequence/version |
| `OrderIntent` | account, strategy version, instrument, side, quantity/type/price, decision time, data ref, unique intent key, reason |
| `RiskVerdict` | pass/reject/abstain, reason codes, measured limits, policy/state versions, checked time; pass yields short-lived `ApprovedIntent` |
| `OrderEvent` | intent and broker IDs, monotonic sequence, event type, broker event time, received time, quantity/price, raw ref |
| `AuditEvent` | actor/service, action, target/version, timestamp, correlation ID, previous/event hash, redacted details |

## Port signatures

```text
SourceAdapter.fetch(request, cursor) -> ProviderEnvelope[] | SourceError
Validator.validate(envelope, rules_version) -> CuratedRecord[] | QuarantineRecord
SnapshotStore.publish(records, parent_version) -> SnapshotRef | Conflict
AsOfRepository.query(snapshot, available_by, universe) -> PointInTimeData | Incomplete
FeatureEngine.build(spec, snapshot, decision_schedule) -> FeatureSet | LeakageError
Backtester.run(strategy_version, snapshot, cost_model, split_plan) -> ResearchRun | InvalidRun
Registry.eligible(strategy_id, account_policy, at) -> StrategyVersion | Ineligible
PortfolioPlanner.propose(signals, state, policy) -> PortfolioProposal | Infeasible
RiskGate.evaluate(proposal, fresh_state, policy, market_state) -> RiskVerdict
ExecutionGateway.submit(approved_intent, idempotency_key) -> OrderState | UnknownState
BrokerAdapter.place/cancel/query(...) -> BrokerResult | BrokerUnknown
Ledger.reconcile(broker_snapshot, local_events) -> ReconciliationResult
```

Errors are values with stable codes and retryability. Network timeout during order placement returns unknown external state; no blind retry. `ApprovedIntent` is bound to one account, policy, strategy, snapshot, state version, order intent hash, expiry, and mode. The execution gateway verifies all bindings and persists the idempotency key before any external side effect. Paper and live adapters share contracts, but only paper exists in the first slice.

## State machines

Dataset: `RECEIVED -> VALIDATED | QUARANTINED -> PUBLISHED`; correction creates a new version. Strategy: `DRAFT -> TESTED -> PAPER_ELIGIBLE -> LIVE_APPROVED -> SUSPENDED/RETIRED`, with all transitions audited and no automatic live promotion. Order: `CREATED -> RISK_APPROVED -> SUBMITTING -> ACKNOWLEDGED/PARTIAL/FILLED/CANCELLED/REJECTED/UNKNOWN`; `UNKNOWN` triggers query/reconciliation before further submission. Emergency stop blocks new intents and initiates defined cancel policy; it does not assume existing broker orders vanished.
