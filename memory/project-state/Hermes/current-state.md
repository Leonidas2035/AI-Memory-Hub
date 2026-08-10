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

- Added deterministic H3 event detection, trigger routing/arbitration, disabled execution authority boundary, and event correlation. (EP-20260810-015)
- Added fail-closed SHADOW integration boundaries and explicit open reduceOnly mapping. (EP-20260810-008)
- No verified implementation recorded yet.

## Known Issues

- One real Codex SHADOW invocation returned non-zero; adapter failed closed and no exchange mutation occurred.

## Latest Verification

- python -m pytest -q: 26 Hermes deterministic H1/H2/H3 tests passed.
- python -m pytest tests/test_codex_h1_integration.py -q: 9 deterministic fixture tests passed.

## Last Verified

- 2026-08-10

## Latest Decisions

- Events EVT-9fd066065c06, EVT-4c0ea31f8218, EVT-84edcb557227; Codex HOLD for BTCUSDT; valid until 2026-08-10T19:38:16+00:00; shadow validation SHADOW_ACCEPT.
- Codex REPLAN_REQUIRED for BTCUSDT; valid until 2026-08-10T19:31:36+00:00; shadow validation SHADOW_ACCEPT.
- Codex WAIT_FOR_LEVEL for BTCUSDT; valid until 2026-08-10T20:21:13+00:00; shadow validation SHADOW_ACCEPT.
- Codex WAIT_FOR_LEVEL for BTCUSDT; valid until 2026-08-10T20:08:55+00:00; shadow validation SHADOW_ACCEPT.
- Codex WAIT_FOR_LEVEL for BTCUSDT; valid until 2026-08-10T20:08:29+00:00; shadow validation SHADOW_ACCEPT.

## Next Actions

- Keep scheduler disabled until legacy execution paths are technically enforced.
- Review newer valid plan before any future supervised mode.
