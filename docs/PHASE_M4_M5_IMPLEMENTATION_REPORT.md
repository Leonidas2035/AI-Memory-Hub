# Phase M4 & M5 Implementation Report — Quarantine Inbox, Watchdog & Canary

## Summary

Implemented Phase M4 (zero-trust quarantine inbox & strict command dispatcher with lazy offline transcriber adapter) and Phase M5 (persisted per-job circuit breaker, deterministic health watchdog, daily canary report, and static least-privilege `systemd` user templates) on branch `feat/m4-m5-quarantine-watchdog-canary` (base `8143bae`).

## Files Created & Updated

### New Files
- `src/ai_memory_hub/inbox_gateway.py`:
  - `StrictInboxDispatcher` enforcing non-empty exact integer `allowed_user_ids`, rejecting group/channel chats fail-closed, enforcing fixed command whitelist (`/status`, `/audit_summary`, `/note`, `/proposals`, `/pause_alerts`), and quarantining all forwarded/link/file/voice/`/note` intake into `inbox/quarantine/` with `trust_level: untrusted`, `source_kind`, `received_at`, `sha256`, and `privacy_redactions` after `PrivacyBoundary` sanitization.
  - `TranscriberProtocol`, `OptionalDependencyMissing`, and lazy `FasterWhisperLocalTranscriber` (CPU `int8`, `local_files_only=True`, zero cloud calls).
- `src/ai_memory_hub/watchdog.py`:
  - `JobCircuitBreaker` persisted atomically under `.runtime/watchdog/circuit_breaker.json`, tripping to `DISABLED` after `max_consecutive_failures` (default `3`) with sanitized error reasons and alert events, plus explicit `reset(job_id)`.
  - `HealthWatchdog` & `CanaryReport` checking vault health, `SnapshotManager.verify_integrity()`, optional read-only `--release-json`, heartbeat freshness, and circuit-breaker states; outputs compact `GREEN`/`RED` Telegram-ready summary with `🟢`/`🔴` and zero secrets.
- `deploy/systemd/user/`: Static least-privilege templates (`aimemory-dream.service`/`.timer`, `aimemory-watchdog.service`/`.timer`) with `NoNewPrivileges=true`, `ProtectSystem=strict`, `PrivateTmp=true`, tightly scoped `ReadWritePaths=`, not auto-installed or auto-enabled.
- `tests/test_inbox_gateway.py`: Tests for allowlist/group-chat rejection, command whitelist, quarantine sanitization & `trust_level: untrusted`, `DreamEngine` exclusion, CLI `inbox ingest` / `list-quarantine`, and lazy transcriber `OptionalDependencyMissing`.
- `tests/test_watchdog_canary.py`: Tests for circuit-breaker trip/sanitize/persist/reset, canary `GREEN` on clean vault, `RED` on stale heartbeat & tampered active manifest, and CLI `watchdog check` exit code `1`.
- `docs/PHASE_M4_M5_IMPLEMENTATION_REPORT.md`: This report.

### Updated Files
- `src/ai_memory_hub/cli.py`: Added `inbox` (`ingest`, `list-quarantine`) and `watchdog` (`check`, `reset-job`) subcommands.

## Offline Verification Results

- **Pytest:** `/home/layman/AI-Memory-Hub/.venv/bin/pytest -q /home/layman/AI-Memory-Hub/tests` -> **73 passed** (66 existing + 7 new M4/M5 tests).
- **Vault validation:** `/home/layman/AI-Memory-Hub/.venv/bin/aimemory --vault /home/layman/AI-Memory-Hub validate` -> `valid: true`, `records: 78`, `failures: []`.
- **Diff check:** `git -C /home/layman/AI-Memory-Hub diff --check` -> **PASS**.
- **Scope safety:** Zero writes to `/home/layman/Hermes-GPT` or `/home/layman/.hermes`; zero network/API/LLM calls; no `shell=True`; no `git push`; `CONTEXT_TRANSFER.txt`, `.obsidian/`, and uncommitted August 2026 memory files untouched.
