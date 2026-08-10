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

## Ingestion and promotion

```text
Inbox raw input → classify/extract → validate → deduplicate → episode/candidates → explicit promotion
```
