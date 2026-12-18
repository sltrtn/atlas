# Verification strategy

## Test layers

| Layer | Evidence required |
| --- | --- |
| Unit/property | Price/quantity precision, corporate actions, calendar boundaries, risk inequalities, state-machine transitions and idempotency |
| Contract | Provider, store, strategy, broker and model adapters against versioned schemas and typed errors |
| Integration | Ingest → snapshot → research → risk → paper ledger, with migrations, checksum and restart recovery |
| Statistical | Walk-forward and holdout discipline, leakage traps, cost sensitivity, multiple trials, benchmark and uncertainty computation |
| Security | Prompt injection, malformed inputs, role/capability separation, secret redaction, dependency/license scan |
| Failure injection | Feed outage/staleness, disk full, power/crash mid-write, broker timeout/duplicate ack/partial fill, lost alert, clock drift |
| Operational | Backup restore, emergency stop, reconciliation and incident runbook drills |

Use synthetic fixtures for edge cases; label them synthetic. Any real dataset used in CI must be licensed for that use and sanitized as required. Golden financial calculations need independently checked expected values. Tests must verify that data published after a decision timestamp is excluded, symbols are mapped by effective date, and a delisted constituent remains in historical universes. A missing benchmark or cost model must invalidate a research report rather than quietly defaulting.

## Gates by mode

- Research: deterministic run manifest, data quality and leakage tests, reproducible results, documented limitations.
- Advisory: source citation fidelity, risk proposal checks, human-readable reasons, no order endpoint.
- Paper: ledger/restart/idempotency tests and sustained reconciliation with simulated fills.
- Live: external compliance approval, broker sandbox contract, production-like failure drills, off-host recovery, signed strategy/policy approvals, and operator runbook. No live tests that place real-money orders during development.

## CI and local checks (planned)

Current local check: `python3 -m unittest discover -s tests -v` runs synthetic standard-library tests, including the public demo/verification commands; see [Progress](PROGRESS.md) for actual results. Future gates: pinned Python environment, formatting/lint/type check, coverage of critical branches, migrations from empty and prior schema, software bill of materials/license and secret scans, and target-hardware restore testing. Run focused tests on each change, broader gates on release. Record actual commands and results in `docs/PROGRESS.md` or release artifacts.
