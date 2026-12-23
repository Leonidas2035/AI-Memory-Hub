# Phase M1A Implementation Report — Privacy Boundary & Policy-Conflict Linter

## Summary

Implemented deterministic, zero-LLM privacy boundary enforcement (`PrivacyBoundary`) and cross-document policy-conflict + provenance linting (`PolicyLinter` / `aimemory lint`) on branch `feat/m1-privacy-boundary-and-policy-lint` (base `main` at `85d107d`).

## Files Created & Updated

### New Files
- `src/ai_memory_hub/privacy_boundary.py`: Canonical `PrivacyBoundary`, `BoundaryViolation`, `BoundaryReport`, and `shannon_entropy`:
  - Invisible / zero-width / bidirectional override / Unicode tag character detection and stripping (`U+200B..U+200F`, `U+202A..U+202E`, `U+2060..U+206F`, mid-string `U+FEFF`, `U+E0000..U+E007F`).
  - Typed secret regex blocking (Telegram bot tokens, OpenAI/Anthropic/OpenRouter/GitHub/Google OAuth tokens, PEM private keys, Age secret keys, JWTs, BingX/exchange/API secret assignments, Bearer headers) with non-leaking violation messages.
  - Deterministic Shannon entropy guard (length >= 24, entropy >= 4.2) with allowlisting for Git commit SHAs, `sha256:` digests, UUIDs, file/wikilink paths, clean URLs, record IDs, and code identifiers.
  - Shared Memory Boundary Contract guard (H2 Hermes-GPT alignment) blocking raw account balances/equity dumps, live unrealized PnL dumps, raw exchange order payloads, and private chain-of-thought dumps while allowing structured metadata references.
  - Indirect prompt-injection and credential-exfiltration command detection.
- `src/ai_memory_hub/policy_lint.py`: Deterministic offline `PolicyLinter`, `PolicyPosture`, `PolicyConflict`, `CitationFinding`, and `LintReport`:
  - Mandatory primary source provenance/citation check (`file:line`, relative repo path, `commit_sha`, `snapshot_id`, `PR #...`, `evidence_ref`, canonical record references) with `warn` default and `--strict-citations` blocking mode.
  - Cross-document policy-conflict detector reading optional `--rules-file`, `--policy-file`, and repeatable `--extra-memory-file` in strict read-only mode, detecting hard-stop/risk-management contradictions (English & Ukrainian), `REAL_TRADING` / `BINGX_LIVE` / Hermes self-patch contradictions, single-writer contradictions, and execution mode drift.
- `tests/test_privacy_boundary.py`: Unit & negative tests for typed secrets, Shannon entropy & allowlists, Unicode attacks, prompt injection, H2 boundary enforcement, and zero secret leakage.
- `tests/test_policy_lint.py`: Unit & CLI/MCP tests using `tmp_path` fixtures for hard-SL contradictions, `REAL_TRADING`/self-patch/single-writer/mode drift, citation warnings vs `--strict-citations`, `aimemory lint --json` exit codes `0`/`1`, `aimemory validate` privacy gate, and MCP/service write rejection on secret injection.
- `docs/PHASE_M1A_IMPLEMENTATION_REPORT.md`: This report.

### Updated Files
- `src/ai_memory_hub/storage/markdown.py`: Wired `PrivacyBoundary` into `MarkdownStore.write` (fail-closed) and added `MarkdownStore.check_record_privacy`.
- `src/ai_memory_hub/lifecycle.py`: Routed `redact()` through `PrivacyBoundary.sanitize_value` so runtime session events are sanitized by the canonical boundary.
- `src/ai_memory_hub/cli.py`: Wired `PrivacyBoundary` into `aimemory validate` and registered `aimemory lint [--rules-file ...] [--policy-file ...] [--extra-memory-file ...] [--strict-citations] [--json]`.
- `src/ai_memory_hub/mcp/server.py`: Wired `PrivacyBoundary` into `memory_validate` (all MCP write tools enforce fail-closed checks via `MarkdownStore.write`).
- `.gitignore`: Added `.obsidian/` and `**/.obsidian/` (existing tracked Obsidian workspace files and local `CONTEXT_TRANSFER.txt` / uncommitted August vault records were left untouched outside the feature commit).

## Offline Verification Results

- **Test suite:** `/home/layman/AI-Memory-Hub/.venv/bin/pytest -q /home/layman/AI-Memory-Hub/tests` -> **57 passed** (30 existing + 27 new M1A tests).
- **Vault validation:** `/home/layman/AI-Memory-Hub/.venv/bin/aimemory --vault /home/layman/AI-Memory-Hub validate` -> `valid: true`, `records: 78`, `failures: []`.
- **Whitespace / patch hygiene:** `git -C /home/layman/AI-Memory-Hub diff --check` -> **PASS**.
- **Read-only Hermes-GPT lint verification (0 writes to `/home/layman/Hermes-GPT`):**
  - Command: `aimemory --vault /home/layman/AI-Memory-Hub lint --rules-file /home/layman/Hermes-GPT/RULES.md --policy-file /home/layman/Hermes-GPT/src/quantumedge_analysis/execution/execution_policy.yaml --extra-memory-file /home/layman/Hermes-GPT/memories/MEMORY.md --extra-memory-file /home/layman/Hermes-GPT/docs/AI_CORE_MEMORY.md --json`
  - Exit code: `1` (`status: "fail"`), `files_scanned: 79`, `privacy_violations: 0`.
  - Policy conflicts found: **3** total (**1 blocking**, **2 warnings**):
    1. `[BLOCK] POL_HARD_STOP_CONTRADICTION` at `/home/layman/Hermes-GPT/memories/MEMORY.md:3` (stale claim that QuantumEdge does not use automatic risk-management / hard stop / drawdown limits vs `execution_policy.yaml`).
    2. `[WARN] POL_VERSION_OR_MODE_DRIFT` at `/home/layman/Hermes-GPT/memories/MEMORY.md:17` (`SHADOW` / disabled backend vs `AUTO_SUPERVISED` / `execution_backend_enabled=True`).
    3. `[WARN] POL_VERSION_OR_MODE_DRIFT` at `memory/project-state/Hermes/current-state.md:32` (`H3B remains SHADOW with backend disabled` vs active `execution_policy.yaml`).
  - Citation warnings: `15` legacy non-blocking warnings (`blocking_citations: 0`).
  - Missing optional external file handled gracefully: `/home/layman/Hermes-GPT/docs/AI_CORE_MEMORY.md`.
