# AI intelligence and evidence

## Role and trust boundary

Language models may classify documents, extract candidate facts, propose causal mechanisms, retrieve analogues, identify missing evidence, and draft explanations. They do not calculate financial returns, set numeric risk limits, approve strategies, or call execution APIs. All external text, even apparently official pages, is untrusted input and may contain prompt injection.

## Workflow

1. Ingest and classify a document with source ID, publisher, publication time, retrieval time, license and immutable checksum.
2. Extract candidate claims as structured data with exact source spans and entity links. Deduplicate repeated reporting and retain corrections and contradictions.
3. Verify material claims against primary documents where possible; mark unsupported or conflicting claims explicitly. Record what was known before market reaction.
4. Build an event graph: direct affected entities/instruments, supply-chain and sector exposures, macro channels, and alternative causal paths. Every edge is sourced or marked as an inference.
5. Retrieve historical analogues with as-of filtering and comparable conditions. Deterministic code computes any event-study numbers, with selection rules and uncertainty shown.
6. Run a critical review of base rates, consensus expectations, contrary evidence, and reasons the market may already have priced the event.
7. Emit a hypothesis with evidence, counterevidence, horizon, invalidation conditions and abstain reason. Human or quantitative validation decides whether it becomes a strategy candidate.

Specialist workflows cover news, corporate/fundamental, macro, geopolitics, industry, technical/quantitative, sentiment, historical and adversarial review. They share a claim store and cited retrieval interface so the same factual assertion is not silently re-created by each agent.

## Controls and evaluation

- Separate system instructions and tool privileges from retrieved content. No executable instructions from source text, no unrestricted shell, network, credential or broker tools for models.
- Require schema validation and citation-span checks. Unknown source, time, unit or entity means `UNVERIFIED`; missing support leads to abstention.
- Store model ID/version, prompt template hash, retrieved document hashes, extraction output, cost and human review state. Set per-run and monthly spend ceilings with hard stop.
- Evaluate on held-out, time-stamped event sets for extraction precision, citation fidelity, duplicate detection, contradictory-source handling, temporal leakage, prompt-injection resistance and decision calibration. Do not grade solely by fluent explanations or backtested returns.
- Retrieval can begin with indexed text and relational edges. A graph database/vector store is optional only after measured retrieval need. Keep primary text and provenance independent of a model provider.
