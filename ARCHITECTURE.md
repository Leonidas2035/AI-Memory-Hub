# Architecture

## Overall system

```text
Human → Obsidian → Markdown Memory Vault ← Git
                         ↑        ↓
AI agents → MCP Memory API → Memory Service → SQLite index (derived)
```

## Memory lifecycle

```text
Raw input → short-term context → episodic memory → validation → semantic memory
                                  ├→ decisions
                                  ├→ tasks
                                  └→ project state
```

Promotion records provenance and never turns an unverified claim into fact automatically.

## Agent session lifecycle

```text
Codex session start → .runtime/short-term session JSON → selected observable events
→ complete → episodic Markdown → validated project-state delta → pending promotion candidates
```

Runtime sessions are ignored by Git. Episodes are historical evidence; candidates are reviewed under the conservative `manual` policy before a semantic record is written. Deduplication uses documented lexical token Jaccard similarity (duplicate ≥0.72; possible conflict ≥0.45), never embeddings or automatic conflict resolution.

## Codex retrieval workflow

```text
active project → project state → accepted decisions → relevant semantic notes
              → recent episodes → active/blocking tasks → focused work
```

## Future ChatGPT remote workflow

```text
ChatGPT → authenticated TLS Streamable HTTP MCP → allow-list/rate limit/audit → Memory Service
```

This is architecture only; the MVP is local STDIO and is not publicly exposed.

## TickerSage adapter

```text
TickerSage (optional) → MarketDataProvider → research observation → validated conclusion → semantic memory
```

Raw candles stay in a dedicated market-data subsystem, not Git Markdown.

## Market research boundary

```text
Codex host provider → external_result observation → research → hypothesis → validation evidence
```

The local hub never calls Codex-host tools. Provider failure is a first-class observation state, and neither live chart context nor an indicator observation is semantic trading knowledge.

## Structured quantitative data

```text
Binance public klines → validated CandleBatch → ignored Parquet → deterministic FeatureSet → BacktestEvidence
```

Markdown stores dataset/feature/evidence metadata only. Raw candles never enter context bundles; future MarketDataHub and local Parquet providers fit this structured-data boundary.

## Ingestion and promotion

```text
Inbox raw input → classify/extract → validate → deduplicate → episode/candidates → explicit promotion
```
