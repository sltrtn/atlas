# Simulated durable gateway contract

Status: **implemented, tested and simulated locally**. `atlas/gateway.py` connects the independent paper risk gate to the network-free `SimulatedBroker`. It has no credential, HTTP client, configurable endpoint, or live mode. `gateway-demo` produces a versioned synthetic fixture and `verify-gateway-demo` checks it.

## Contract and invariants

`enqueue` receives a checksum-verified `Snapshot`, exact-hash paper `Policy`, NSE/BSE exchange, BUY/SELL side, positive whole-share quantity, positive INR `Decimal` limit, timezone-aware decision time, and expiry of 1–3600 seconds. The snapshot must be synthetic and match the policy's single instrument. For this fixture, the limit equals the last decision close. The stable intent key hashes account, strategy, session and order terms. A SQLite transaction records the risk verdict and, on `PASS`, a `QUEUED` order bound to policy hash, strategy version, snapshot ID, decision bar, verdict hash and expiry. An account/strategy/session admits one order. A changed policy cannot silently replace the stored account policy.

`dispatch` accepts only a queued key, rechecks broker cash/positions, emergency stop, current deterministic risk and expiry, then commits `SUBMITTING` **before** calling the simulator. A lost acknowledgement becomes `UNKNOWN`. Neither `UNKNOWN` nor `SUBMITTING` is resubmitted. `reconcile` reads the simulator by client ID and updates `OPEN`, `PARTIAL`, `FILLED`, `CANCELLED` or `REJECTED`; a missing readback after submission remains `UNKNOWN`. Cash and shares must match full broker readback, including no unexpected nonzero instrument position. Desync stops new orders. All state changes and risk verdicts write hash-linked audit events without secrets. The SQLite file is schema version 1; unknown or unversioned existing stores are refused. `backup` creates a consistent SQLite copy and checks its integrity.

An INR amount is stored as a decimal string; quantity is whole shares; `decision_at` and `expires_at` are UTC ISO 8601 timestamps; sessions are `YYYY-MM-DD`. The input snapshot manifest and paper policy supply provenance. Error states include risk `REJECT`/`ABSTAIN`, `UNKNOWN` broker acceptance, `BROKER_DESYNC`, expiry, malformed audit, and unsupported schema. An exception before a confirmed broker result leaves `SUBMITTING` for readback, never an automatic replay.

## Failure and recovery procedure

1. Stop creating intents and inspect the account/order status and audit chain in the same SQLite file. Do not edit an `UNKNOWN`/`SUBMITTING` row into a retryable state.
2. Reopen the database with `connect`; it verifies the audit chain. Recover an uncertain order by querying the simulator's client ID via `reconcile`. If no authoritative readback exists, keep the order uncertain and the account blocked from new intents.
3. Compare broker cash and every position to the local account. A mismatch sets durable `stopped=1`; investigate the source and retain the audit trail. `stop` also persists an emergency stop. There is intentionally no automatic reset.
4. Take a consistent `backup`, reopen it and compare `status`. Keep a protected off-host copy in an actual deployment; a local hash chain alone does not defeat a privileged attacker.

For the complete local drill, run `python3 -m atlas gateway-demo --output data/gateway-check` in a new directory, then `python3 -m atlas verify-gateway-demo --output data/gateway-check`. The drill traverses queued, lost acknowledgement, open, partial fill and filled states. The verifier recomputes the paper fixture and risk approval, checks the audit chain, order lifecycle and final cash/shares. `python3 -W error::ResourceWarning -m unittest discover -s tests -v` covers crash, timeout, stale data, expiry, stop, desync, schema and tampering paths.

## Limits before production

The broker is in memory; the SQLite ledger persists but the simulated broker does not survive a real process restart. This models an external broker only while the test retains the simulator object. The account model has one instrument and initial equity anchors; it lacks daily equity reset, portfolio risk, reservations across multiple orders, manual trades, broker fees, market calendar, price bands, tick sizes, corporate actions, operator identity, clock health, alert delivery, and actual broker trade/funds reconciliation. The current 64-character intent key needs a broker-specific persisted ID/tag mapping because broker field limits differ. No supported broker sandbox or actual API behavior has been tested. This is a fault-tested engineering slice, not a production order gateway or evidence that the momentum strategy works.

See [execution sprint](EXECUTION_SPRINT.md), [next tasks](NEXT_TASKS.md), and [production gates](PRODUCTION_PLAN.md).
