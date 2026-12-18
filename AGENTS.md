# ATLAS engineering instructions

These instructions apply to this repository. Read `README.md`, `docs/ARCHITECTURE.md`, `docs/RISK_POLICY.md`, and `docs/PROGRESS.md` before changing behavior.

## Non-negotiable boundaries

- Default operating mode is `research`; live execution is absent until a separate, reviewed implementation and explicit authorization. Never place real orders in development or tests.
- AI and externally sourced text are untrusted. They may produce cited hypotheses, never direct broker calls, risk limits, credentials, or computed financial figures.
- Every order intent must pass the independent deterministic risk gate and an idempotent execution gateway. Fail closed on missing, stale, inconsistent, or unlicensed data and on unknown broker state.
- Do not hardcode account size, risk appetite, broker, exchange, data provider, or expected return. Use versioned account policy and provider adapters.
- Preserve point-in-time data and source lineage. No retrospective data may enter a historical decision before its actual availability time.
- Do not add paid services, credentials, live order capability, or an external data dependency without an explicit decision and approval.

## Development workflow

1. Update `docs/DECISIONS.md` for material architectural choices and `docs/PROGRESS.md` for actual status. Use the labels planned, implemented, tested, simulated, and integrated precisely.
2. Define typed inputs, outputs, units, time zones, error states, provenance, and invariants before adding a subsystem. Keep infrastructure behind ports; avoid imports from research into execution.
3. Add meaningful tests for point-in-time behavior, numerical calculations, failure handling, reconciliation, and risk boundaries. Keep fixtures synthetic or explicitly licensed.
4. Run focused tests, lint/type checks, and migration checks as applicable. Record commands and results; never report a check that was not run.
5. Keep secrets out of source, logs, fixtures, and artifacts. Pin and review dependency versions and licenses before adoption.
6. Documentation and behavior must agree. Any mode transition, approval, strategy version, and policy change requires an audit event.

## Definition of done for a vertical slice

The slice has a documented contract and threat/failure model, deterministic repeatable outputs from a versioned input snapshot, tests for rejection paths, structured logs without secrets, a recovery procedure, and an updated progress entry. Research results must show costs, benchmark, uncertainty, and limitations.
