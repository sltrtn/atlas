# Execution and paper-operations sprint

Updated 2026-12-18. This sprint moves the existing synthetic research model toward dependable paper operation. The ordered [production backlog](NEXT_TASKS.md) and [release gates](PRODUCTION_PLAN.md) remain the full path. Status below means local evidence, never broker approval or live readiness.

| Sequence | Deliverable | Acceptance evidence | Current state |
| --- | --- | --- | --- |
| S1 | Network-free broker order/readback contract | Duplicate, lost acknowledgement, partial fill, cancel and insufficient funds tests | Tested locally |
| S2 | Durable risk-to-broker simulation | Persisted intent and audit, risk recheck, expiry, stop, `UNKNOWN`, restart and desync tests | Tested and simulated locally; [contract](GATEWAY.md) |
| S3 | Reproducible gateway drill and verifier | One command creates lifecycle; independent command checks provenance, risk, audit and accounting | Tested locally |
| S4 | Seven-day laptop reliability soak | One verified run per India date, idempotent repeat, missing/tamper report and timer procedure | Tested locally; [runbook](PAPER_WEEK.md) |
| S5 | One-instrument permissioned EOD paper trial | Licensed daily source, official calendar/actions, repeatable snapshots, next-session fills, daily ledger reconciliation and source outage drill | Planned; provider and rights unresolved |
| S6 | Portfolio accounting and aggregate risk | Multi-instrument panel, cash reservations, delistings/actions, fees, loss and concentration boundary tests | Synthetic [portfolio research slice](PORTFOLIO.md) tested; reservations, delisting settlement and independent aggregate risk planned |
| S7 | Broker-specific sandbox/shadow adapter | Chosen broker route, account eligibility and API terms, ID mapping, auth, rate limits, readback and outage drills | Planned; broker decision T02 required |
| S8 | Production operations and release evidence | Target Ubuntu install, CI, restore, monitoring, sustained paper soak, security/compliance review and separate live authorization | Planned; G0–G6 |

The next independent engineering slice is multi-session paper account lifecycle with explicit daily equity reset, controlled strategy/policy change records, transaction reservations and structured incident output. In parallel, a source contract and calendar/action completeness report can be built against synthetic fixtures. Actual data ingestion and broker sandbox work depend on the owner's/provider's terms; no service or credential is silently adopted. The existing synthetic study failed its validation gate and is not eligible for promotion.
