# Security model

## Assets and adversaries

Protect broker/API credentials, account data, order authority, research integrity, licensed content, model prompts, audit logs and backups. Threats include stolen credentials, malicious or compromised data feeds, prompt injection, dependency compromise, incorrect operator actions, host failure, and fabricated/replayed broker responses.

## Controls

- Separate OS/service identities for ingest, research, risk and execution when deployed; give research no broker network path or credential access. Use least-privilege API scopes and broker IP/network controls where supported.
- Keep secrets in a managed secret store or protected OS facility, never `.env` in version control. Rotate and revoke, encrypt backups, redact logs, and prohibit secrets in model context.
- Validate schemas and lengths at every boundary; parse files in a constrained process; treat retrieved pages and documents as data. Use allowlisted tool capabilities and no model-driven code execution in production.
- Use signed/versioned deployment artifacts, pinned dependencies, vulnerability and license review, and a documented change approval process. Scan for secrets in CI.
- Require authenticated operator roles, MFA where available, separation of strategy approval from code author and live enablement, and an append-only tamper-evident audit chain with off-host copy.
- Lock down host with full-disk encryption where feasible, security updates, firewall, time synchronization, power protection, and restricted SSH. Keep services bound to localhost or private network unless explicitly secured.
- Back up raw artifacts, manifests, control database, policy/strategy approvals and order ledger. Encrypt and test restoration to an isolated environment. Record RPO/RTO once chosen.

## Incident response

On suspected compromise or inconsistent broker state: persist emergency stop, revoke affected credentials, disable new submissions, reconcile open orders/positions through independent broker view, preserve logs/artifacts, and document operator decisions. Recovery requires verified state and audited restart. A lost laptop or power outage cannot be handled solely by application code; broker-side controls and operator procedures are necessary.
