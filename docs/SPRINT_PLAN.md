# Autonomous research-validity sprint

Plan set on 2026-12-14. Estimated focused engineering time: **9 hours**. The work stays local, uses synthetic fixtures for tests, introduces no paid dependency or broker capability, and preserves the existing demo. Estimates describe a reasonable development block, not elapsed wall-clock time or a promise of market performance.

| Task | Estimate | Deliverable and acceptance |
| --- | ---: | --- |
| 1. Baseline and contracts | 0.5 h | Re-run tests, review current limitations, define versioned action and study contracts. |
| 2. Point-in-time corporate actions | 2 h | Optional source-bound split/dividend file, strict schema and timing validation, immutable checksum in snapshot; malformed/late actions rejected. |
| 3. Action-aware accounting and paper safety | 2 h | Split-adjusted signal history, holdings changes, dividend entitlement/payment, benchmark parity; paper reconciliation abstains on intervening actions. |
| 4. Chronological evaluation | 1.5 h | Fixed train/validation/test schedule, parameter selection without test peeking, cost sensitivity and benchmark comparison; no superiority claim. |
| 5. Failure and reproducibility tests | 1.5 h | Synthetic cases for look-ahead, split/dividend math, missing data, accounting, replay, run-hash stability and tampering. |
| 6. Operator workflow and documentation | 1.5 h | CLI entry points, a fresh reproducible report, model/contract docs, progress log and full local test/compile/link checks. |

## Completion boundary

The sprint can produce a stronger **research/paper engineering model**. It cannot establish profitable trading, satisfy exchange data rights, verify official calendars, or test the target laptop without those external inputs. Stop neither on missing market data nor on absent package tooling; complete the synthetic and user-supplied-file paths and record the remaining gates.

## Result of this development pass

All six planned work items were implemented and exercised locally. The action file is checksum-bound; split, dividend, timing and ambiguous-entitlement failures have tests. Research applies split-adjusted signals and dividend receivables. Paper settlement rejects intervening actions. The chronological study selects on train, gates on validation at normal and higher costs, and leaves the final holdout sealed after a failed gate. Both public demo workflows and both report verifiers ran. The full local suite passed with resource warnings treated as errors. These are **estimated work packages completed**, not a claim that nine wall-clock hours elapsed.

The next development block should address: a permissioned source and authoritative calendar/action master; broader corporate actions and delisted history; multi-instrument portfolio simulation and capacity/impact; walk-forward evaluation with a persistent holdout registry; target Python/runtime and 8 GB laptop recovery testing. None of those can be called complete from the synthetic runs.
