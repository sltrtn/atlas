# Deployment profiles

## Lightweight laptop profile (target)

Target: ninth-generation i5, 8 GB RAM, 1 TB HDD, lightweight Ubuntu Server or equivalent, no GPU. Run one bounded Python worker and a local operator interface on a single host, with jobs scheduled outside market-critical periods. Start with EOD batch ingestion, immutable Parquet partitions, DuckDB analytical queries and a transactional control store. SQLite is acceptable only for the first paper-only slice after concurrency, backup and crash tests; PostgreSQL is preferred before multi-process execution or live operations. Keep logs bounded/rotated, cap CPU threads and query memory, stream large files, and avoid all-day LLM processes or local model assumptions. A small local model is optional after measurement; cloud AI calls need hard cost caps and redacted context.

This profile covers research, advisory and paper operation. A future Indian retail live topology is subject to broker/exchange rules; the laptop cannot be presumed a lawful general-purpose client-hosted algo server. See [Execution](EXECUTION.md).

An HDD increases random-I/O latency; batch sequential writes, compact analytical files, and leave free disk for WAL/temp/backup. Reserve resources for the OS and recovery, with actual limits set after profiling. No GPU requirement. Docker Compose may package later services, but native systemd units are a simpler initial option. The operator API should be localhost/private-network only. UPS and verified off-device backups matter for an unattended laptop.

## Scalable production profile (future)

Move the same ports to managed or dedicated PostgreSQL for transactions, object storage for immutable artifacts, separate workers for ingestion/research, a private execution service with isolated credentials, and a read-only API/dashboard. Add message queue only if durable job/outbox throughput or isolation measurements justify it. Use replicas/point-in-time recovery, centralized observability, network segmentation, secret management, and isolated staging. Keep risk and execution synchronous at the decisive boundary even if research is distributed. Horizontal scale must preserve one logical owner or transactional coordination per account/order key.

## Environment and release prerequisites

The inspected development host is Fedora Linux with Python 3.15.0, no `pip`, Docker, or `psql`, and approximately 15 GiB RAM. It is not the specified target hardware. Select and pin a Python version with tested binary wheels (proposed 3.12/3.13), package manager and lockfile before implementation. Verify package support on Ubuntu x86_64; DuckDB's [Python install requirements](https://duckdb.org/docs/guides/python/install) and Polars' [installation guidance](https://docs.pola.rs/user-guide/installation/) are starting points, not compatibility proof for the full stack.

Deploy by immutable build/version; apply migrations with backup and rollback plan; run health checks and restore test; verify clock, market calendar, source license, alert channel, risk policy and emergency stop. Research/paper releases should never package live broker credentials. Production change records include artifact hashes and operator approval.

## Configuration groups

`runtime` (mode, resource caps, schedule), `market` (calendar/time zone/venue), `sources` (rights and secret refs), `storage` (paths/retention/encryption), `research` (cost model and split plan), `account_policy` (limits), `ai` (provider/model/spend caps), `observability` (logs/alerts), and eventually `broker` (adapter and secret ref). Configuration is schema-validated, versioned, and audited; missing safety-critical fields fail startup or abstain.
