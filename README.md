# ATLAS

**Autonomous Trading, Learning, Analysis & Snacks** — a paper-first trading engine. The snacks are aspirational; the risk checks are mandatory.

ATLAS is a modular financial intelligence and trading platform under construction. The first market scope is Indian cash equities and ETFs. A runnable, standard-library **engineering validation** model now imports a permissioned single-instrument EOD CSV, runs a deterministic momentum baseline against buy-and-hold, applies paper risk policy, and stores paper intents/fills in SQLite. It has no market feed, broker integration, real-money order capability, or performance claim. No live trading is enabled.

## Run the working model

```bash
python3 -m atlas demo --output data/my-demo
```

This one command writes synthetic bars, two snapshots, a paper ledger and `data/my-demo/report.json`. It uses generated data and simulated historical time. It requires Python 3.12+ and no third-party packages. Choose a fresh output directory for each run. The model can also import a permissioned CSV; see the [operator guide](docs/FIRST_SLICE.md) and [model card](docs/MODEL_CARD.md).

```bash
python3 -m atlas verify-demo --output data/my-demo
```

Verification checks snapshot hashes and lineage, recomputes the research report, checks the audit chain, and reconciles the reported paper cash and shares with the ledger. It requires the same source version used to create the report.

For the next research workflow, run `python3 -m atlas study-demo --output data/my-study`, then `python3 -m atlas verify-study --store data/my-study/snapshots --report data/my-study/study-report.json`. This synthetic study exercises a split, a dividend, chronological train/validation/test windows, and higher-cost sensitivity. See the [study guide](docs/STUDY.md).

To exercise the new durable simulated order gateway, run `python3 -m atlas gateway-demo --output data/my-gateway`, then `python3 -m atlas verify-gateway-demo --output data/my-gateway`. This checks a risk-approved synthetic order through lost acknowledgement, partial fill and reconciliation. It never contacts a broker. For a seven-day unattended synthetic reliability check on another laptop, see the [paper week runbook](docs/PAPER_WEEK.md). **No market is observed live in this setup.**

To test a multi-stock research portfolio, run `python3 -m atlas portfolio-demo --output data/my-portfolio`, then `python3 -m atlas verify-portfolio-demo --output data/my-portfolio`. It shares virtual cash across two generated stocks, trades after decisions, accounts for costs and a dividend, and compares with a passive basket. Its positive synthetic result is not evidence of a tradable edge. See the [portfolio contract](docs/PORTFOLIO.md).

## Start here

| Need | Document |
| --- | --- |
| Goals, scope, and open decisions | [Vision](docs/VISION.md), [Requirements](docs/REQUIREMENTS.md) |
| Components and contracts | [Architecture](docs/ARCHITECTURE.md), [Domain model](docs/DOMAIN_MODEL.md) |
| Data and research | [Data sources](docs/DATA_SOURCES.md), [AI intelligence](docs/AI_INTELLIGENCE.md), [Quantitative research](docs/QUANTITATIVE_RESEARCH.md) |
| Safety and operations | [Risk policy](docs/RISK_POLICY.md), [Execution](docs/EXECUTION.md), [Security](docs/SECURITY.md), [Deployment](docs/DEPLOYMENT.md), [Testing](docs/TESTING.md) |
| Delivery | [Roadmap](docs/ROADMAP.md), [Decisions](docs/DECISIONS.md), [Progress](docs/PROGRESS.md) |
| Running the current slice | [First slice guide](docs/FIRST_SLICE.md) |
| Model definition and limits | [Model card](docs/MODEL_CARD.md) |
| Chronological evaluation | [Study guide](docs/STUDY.md) |
| Point-in-time membership | [Universe intake](docs/UNIVERSE.md) |
| Multi-instrument coverage | [Panel quality gate](docs/PANEL.md) |
| Multi-stock research | [Portfolio simulator](docs/PORTFOLIO.md) |
| Production release gates | [Production plan](docs/PRODUCTION_PLAN.md) |
| Trade execution prerequisites | [Execution discovery](docs/EXECUTION_DISCOVERY.md) |
| Broker options and task backlog | [Broker options](docs/BROKER_OPTIONS.md), [Next tasks](docs/NEXT_TASKS.md) |
| Simulated execution and laptop soak | [Gateway contract](docs/GATEWAY.md), [Execution sprint](docs/EXECUTION_SPRINT.md), [Paper week runbook](docs/PAPER_WEEK.md) |

## Proposed first working slice

The current single-instrument implementation covers the core path with synthetic tests. It can check a supplied calendar and model simple splits and cash dividends in research; its paper ledger blocks unresolved actions. Authoritative data/calendar rights, delisted coverage, broader action types, statistical uncertainty, capacity, Parquet storage and target-hardware testing remain open before this can support investment conclusions. See [First slice guide](docs/FIRST_SLICE.md) and [Roadmap](docs/ROADMAP.md).

## Repository status

This directory was empty and was not a Git repository at initial inspection on 2026-12-14. The development host exposed Python 3.15 without `pip`, and had no Docker or PostgreSQL client. It is a 15 GiB Fedora environment, distinct from the target 8 GB Ubuntu laptop. The standard-library tests pass here; the target environment and external integrations remain unverified. See [Progress](docs/PROGRESS.md).
