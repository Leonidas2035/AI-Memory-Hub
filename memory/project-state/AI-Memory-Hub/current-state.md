---
id: PRJ-AIMEMORYHUB
type: project-state
created: '2026-08-10'
updated: '2026-08-10'
source_type: repository
source_agent: codex
source_reference: session-lifecycle
author: codex
confidence: 0.9
verification_status: verified
project: AI-Memory-Hub
tags:
- project-state
---

# Current State

## Status

MCP-enabled Markdown/SQLite MVP is implemented and search behavior is verified locally.

## Implemented

- Added typed session, promotion, project-state delta, context bundle, redaction, and lifecycle services (EP-20260810-004)
- Added cohesive lifecycle, promotion, preview, and context MCP tools (EP-20260810-004)
- Added session, promotion, and context CLI commands (EP-20260810-004)

## Latest verification

2026-08-10: 11 pytest tests passed; health and vault validation passed; index rebuild and CLI searches for the MCP smoke-test title and AI-Memory-Hub passed; MCP server initialization and temporary-vault create/search/update/get integration passed.

## Git

Local implementation commit e1bc146 and remote initial commit 98ff534 were reconciled through a normal merge without rewriting history.

## Known issue

An already-running external MCP process must be restarted or reloaded to use the updated code; newly started MCP servers are verified.

## Next actions

Push the validated merge and search hardening changes to origin/main.

## Latest Decisions

- DEC-0011: Codex orchestrates host-provider result ingestion
- DEC-0012: Market observations are evidence, not semantic trading knowledge
- DEC-0008: Session to episode lifecycle
- DEC-0009: Semantic promotion remains conservative
- DEC-0010: Project state is synchronized from validated session deltas

## Next Actions

- Design Hermes integration without adding execution code.
- Use a verified structured provider before deterministic quantitative calculations.
- Restart Codex to load the freshly installed MCP server code, then begin the TickerSage stage.

## Last Verified

- 2026-08-10

## Latest Verification

- python -m pytest: 27 passed / 0 failed
- Binance public BTCUSDT 1h limit 10 fetch/store/readback: 10 validated candles; 10 read back; dataset DATA-20260810-004
- python -m pytest: 21 passed / 0 failed
- python -m pytest: 17 passed / 0 failed
- fresh MCP stdio client test: session lifecycle completed against a newly launched MCP server

## Known Issues

- TickerSage BTCUSDT spot 1h live request timed out; OBS observation recorded without market values.
