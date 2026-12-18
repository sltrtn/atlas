# Independent risk policy

The risk engine is deterministic and has its own authority over account policy. It receives an immutable proposal and fresh market/account state; it returns `PASS`, `REJECT`, or `ABSTAIN` with coded reasons and measured values. Its configuration is versioned per account, approved by an authorized operator, and never supplied by an LLM or strategy. No numeric default is inferred from capital or user identity.

## Pre-trade checks

| Check | Required behavior |
| --- | --- |
| Mode/approval | Reject if mode disallows destination, strategy version is ineligible, approval expired, or instrument/venue disallowed |
| Data quality | Abstain on stale, missing, quarantined, unlicensed, or conflicting market/account data; define time limits by feed and session |
| Identity/duplication | Reject duplicate intent key or a conflicting outstanding order; require current reconciliation state |
| Position and cash | Check projected quantity, notional, leverage/margin, cash reservation and concentration after all open orders |
| Portfolio exposure | Check gross/net, sector, issuer, correlation or factor limits as configured, and aggregate across strategies |
| Liquidity/execution | Check ADV/participation, spread, price band, tick/lot, expected cost and order-rate limits |
| Loss/drawdown | Halt on daily loss, portfolio drawdown, repeated reject, broker desync, or configured circuit breaker |

Limits must state units, scope, valuation rule, reset calendar, data source and fallback. If a required policy field is absent, the verdict is abstain. The current paper gate evaluates and inserts an intent in one SQLite transaction; it does not issue a portable approval token. A future live risk approval must be short-lived and bound to intent hash, policy version, account-state version and quote/data snapshot. Its gateway must recheck mode, emergency stop, duplicate key, expiration and any newly changed account state before submission. It must not reuse a verdict after a partial fill or cancellation.

## Ongoing controls

Revalue exposures from fresh marks; monitor data lag, fills, open orders, realized/unrealized loss, broker state, API errors and audit-log health. Circuit breakers stop **new** orders, notify the operator and initiate a documented cancel/reconcile workflow. They cannot guarantee liquidation, cancellation, or a loss cap in a gap market. A stop is durable across restarts and requires an audited release. Risk control tests include boundary equality, rounding, currency conversion, stale state, concurrent intents, crash/restart and broker uncertainty.

Live limits and approval roles remain unresolved. The first slice uses explicit paper policy fixtures and produces no real orders.
