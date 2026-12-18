# Vision and scope

## Purpose

Build an evidence-driven platform that converts time-stamped information into reproducible research, risk-bounded portfolio decisions, and eventually approved execution. Greater coverage and consistency are design goals; superior returns remain an empirical question. Abstention is a valid outcome.

## Operating modes

| Mode | Permitted output | Order destination |
| --- | --- | --- |
| Research | Datasets, hypotheses, simulations, reports | None |
| Advisory | Human-readable, risk-reviewed proposal | None |
| Autonomous paper | Risk-reviewed intents and simulated fills | Internal paper ledger only |
| Explicitly authorised live | Risk-reviewed, approved intents | Approved broker adapter, after separate release gates |

The mode is a deployment capability and audited state, not a prompt or user text field. It defaults to research. Live capability requires a separate, explicitly authorized release, broker compliance confirmation, strategy approval, operational readiness, and account consent.

## Design goals

Capital, user, market, broker, strategy, and model independence; explainability; reproducibility; low-resource operation; migration to stronger infrastructure without rewriting domain logic. Initial instruments are Indian listed cash equities and ETFs, with expansion through instrument, calendar, currency, and venue adapters. Derivatives and margin require new risk models and are outside early phases.

## Success measures

For each phase, measure data completeness and corrections, reproducibility, backtest/paper divergence, cost assumptions versus observed execution, drawdown and turnover, incident detection/recovery, and abstention frequency. No fixed performance target or probabilistic claim is presumed.

## Boundaries

No real-money order during development or testing. No guarantee of return. No licensed data redistribution. No LLM-generated market facts or numerical estimates without deterministic evidence and traceable sources. Regulatory and contractual eligibility is a release dependency, not a software feature.
