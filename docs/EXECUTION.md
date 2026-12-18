# Execution and reconciliation

## Modes and capability boundary

Research and advisory deployments contain no order-capable adapter. Paper mode routes risk-approved intents to an internal simulator and append-only ledger. Live mode is a future, separately packaged capability with credentials available only to the execution gateway. Mode cannot be changed by an AI prompt, environment variable alone, or an unaudited dashboard toggle.

## Order lifecycle

1. Persist unique `intent_key` and the approved intent, then reserve account resources transactionally.
2. Check strategy approval, policy/mode, freshness, emergency stop and current state immediately before dispatch.
3. Record `SUBMITTING` with a durable outbox entry. Submit using broker idempotency/client-order ID where supported.
4. Record broker acknowledgment, rejection, partial fills, fills and cancel events with broker IDs and raw response references.
5. On timeout or process crash, query broker by client-order ID and reconcile positions/orders/fills. Do not resubmit blindly. Preserve `UNKNOWN` until resolved by broker truth or operator incident procedure.
6. Derive portfolio and P&L from the event ledger; compare periodically with broker snapshots and halt on discrepancy.

The broker port must define instrument mapping, sessions, market/limit semantics, quantity precision, authentication, token refresh, rate limits, idempotency, fill events, cancellation and balance/position snapshots. A broker-specific compliance checklist and exchange-approved algo tagging are prerequisites for Indian live deployment. Review SEBI's [retail algo framework](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html) and [implementation timeline](https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1759232056254.pdf) with current exchange and broker rules at release time.

NSE's [November 2026 clarification](https://archives.nseindia.com/content/circulars/INSP77559.pdf) says strategies generally run on broker servers, while the static-IP client-hosted route is intended for qualifying tech-savvy clients who develop their own algos. A generic user-independent laptop deployment cannot assume it qualifies. The live topology, hosting, static IP, client undertaking, broker registration and algo tagging must be determined for the actual account and current exchange rules before the execution adapter is built or enabled.

## Live release gate

Requires written strategy version approval, account authorization, regulatory/broker eligibility, licensed live data, threat review, tested emergency stop, restart/reconciliation and disaster recovery drills, monitored paper history with realistic costs, and a controlled small-scale rollout plan. The precise approver and thresholds are open decisions. This documentation grants no live authority.
