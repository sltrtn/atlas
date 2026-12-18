# Chronological research study

This is a deterministic single-instrument research workflow, not a strategy approval or a return forecast. It uses a declared-permission EOD snapshot, optional session calendar, and optional point-in-time split/dividend file. For non-synthetic data, the study requires both a supplied calendar and an action declaration, including an empty action file if the operator has verified none occurred. The software checks consistency with supplied files; it does not verify source rights or the completeness of those files.

## Synthetic end-to-end run

```bash
python3 -m atlas study-demo --output data/my-study
python3 -m atlas verify-study --store data/my-study/snapshots --report data/my-study/study-report.json
```

The demo writes 90 generated sessions, a synthetic calendar, a split, a dividend, a snapshot, a study configuration, and a report. Its venue and prices are fabricated. A `VALIDATION_PASSED_ENGINEERING_ONLY` status does not imply market validity or live eligibility; `ready_for_live` is always false.

## Real-file contract

Import EOD bars as described in [First slice guide](FIRST_SLICE.md). Add `--calendar /path/to/calendar.csv --actions /path/to/actions.csv`. The actions CSV header must be exactly:

```text
action_id,instrument_id,kind,ex_session,pay_session,available_at,numerator,denominator,cash_per_share
```

`SPLIT` requires positive integer numerator/denominator and empty pay/cash fields. `DIVIDEND` requires a positive cash amount per share, a pay session on or after ex session, and empty ratio fields. Each action ID is unique; ex session must exist in the bar snapshot; `available_at` must precede ex-session open. Same-day combinations are rejected because entitlement basis is unspecified. The source's license declaration must cover the action file as well as prices. An action file with only the header is an explicit declaration of no actions in the covered window, not proof that the declaration is true.

The simulator multiplies held shares by the split ratio before trading on ex date and adjusts older closes for momentum comparisons only after the split is effective. It rejects fractional entitlements rather than inventing cash-in-lieu. Dividend entitlement is based on shares held before ex-date open, enters equity as a receivable, and becomes cash after trading on the supplied pay session. An unpaid entitlement remains a receivable at the end of the window. Paper orders crossing an action date are rejected for manual review; paper account corporate-action accounting is not implemented.

## Study configuration

Create a JSON file with exactly these keys:

```json
{
  "initial_cash": "10000",
  "lookbacks": [3, 7, 10],
  "train_end": "2026-02-27",
  "validation_end": "2026-04-03",
  "test_end": "2026-05-08",
  "embargo_sessions": 2,
  "fees_bps": "10",
  "slippage_bps": "5",
  "drawdown_penalty": "1",
  "turnover_penalty": "0.01",
  "validation_max_drawdown": "0.3",
  "cost_stress_multiplier": "2"
}
```

The dates above are illustrative; each must match a session in your snapshot, with at least two sessions in each evaluation window. The configured number of sessions between train/validation and validation/test is excluded from evaluation. `lookbacks` is a predeclared set of one to twenty unique positive integers. At least one penalty must be positive, and the stress multiplier must exceed one. Cost assumptions and capital are operator-supplied scenario inputs, not account defaults.

```bash
python3 -m atlas study --store /private/atlas/snapshots --snapshot SNAPSHOT_ID --config /path/to/study.json --output /private/atlas/study-report.json
python3 -m atlas verify-study --store /private/atlas/snapshots --report /private/atlas/study-report.json
```

The study ranks lookbacks **only on the training window** by net excess return over buy-and-hold minus configured drawdown and turnover penalties. It selects one lookback and evaluates that choice on validation. The engineering validation gate requires positive net excess return at normal and stressed costs and drawdown within the configured limit. If the gate fails, `test` and `test_cost_stress` are `null` and `holdout_state` is `SEALED_AFTER_FAILED_VALIDATION`. If it passes, the study opens the final test window once in that run and reports both cost scenarios. Each window resets cash and benchmark at its first open, while the signal may use earlier bars for warm-up. No test-window metric influences selection or the validation gate. The report binds data, code and configuration hashes and states the number of tried candidates.

## Interpretation and remaining limits

This is one chronological split, not walk-forward proof. Repeatedly changing candidates after seeing the final test would contaminate that holdout. No multiple-testing correction, capacity/impact model, sector/universe coverage, delisted constituents, tax/venue-specific fees, or statistical confidence interval exists. Corporate-action handling covers only simple splits and cash dividends with explicit timing. It does not handle mergers, rights, spin-offs or cash-in-lieu. Use the report to test pipeline and assumptions; do not use its status as trading authorization.
