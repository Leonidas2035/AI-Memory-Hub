---
id: PRJ-HERMES
type: project-state
created: '2026-08-10'
updated: '2026-08-10'
source_type: episode
source_agent: codex
source_reference: session-lifecycle
author: codex
confidence: 0.8
verification_status: verified
project: Hermes
tags:
- project-state
---

# Current State

## Implemented

- Added fail-closed SHADOW integration boundaries and explicit open reduceOnly mapping. (EP-20260810-008)
- No verified implementation recorded yet.

## Known Issues

- One real Codex SHADOW invocation returned non-zero; adapter failed closed and no exchange mutation occurred.

## Latest Verification

- python -m pytest tests/test_codex_h1_integration.py -q: 9 deterministic fixture tests passed.

## Last Verified

- 2026-08-10

## Latest Decisions

- Codex WAIT_FOR_LEVEL for BTCUSDT; valid until 2026-08-10T20:08:55+00:00; shadow validation SHADOW_ACCEPT.
- Codex WAIT_FOR_LEVEL for BTCUSDT; valid until 2026-08-10T20:08:29+00:00; shadow validation SHADOW_ACCEPT.
- Codex WAIT_FOR_LEVEL for BTCUSDT; valid until 2026-08-10T20:08:09+00:00; shadow validation SHADOW_ACCEPT.

## Next Actions

- Review newer valid plan before any future supervised mode.
