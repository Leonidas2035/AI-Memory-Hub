"""Phase M5: Self-healing watchdog, circuit breaker, and daily canary report."""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import yaml

from ai_memory_hub.privacy_boundary import DEFAULT_PRIVACY_BOUNDARY, PrivacyBoundary
from ai_memory_hub.snapshots import SnapshotManager

CIRCUIT_BREAKER_REL = ".runtime/watchdog/circuit_breaker.json"


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, temp_name = tempfile.mkstemp(prefix=".wd-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


class JobCircuitBreaker:
    """Persisted per-job circuit breaker under .runtime/watchdog/circuit_breaker.json."""

    def __init__(
        self,
        vault: Path,
        *,
        max_consecutive_failures: int = 3,
        boundary: PrivacyBoundary | None = None,
    ) -> None:
        if max_consecutive_failures < 1:
            raise ValueError("max_consecutive_failures must be >= 1")
        self.vault = vault.resolve()
        self.max_consecutive_failures = max_consecutive_failures
        self.boundary = boundary or DEFAULT_PRIVACY_BOUNDARY
        self.state_path = self.vault / CIRCUIT_BREAKER_REL

    def _load(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {"schema_version": 1, "jobs": {}, "alerts": []}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"schema_version": 1, "jobs": {}, "alerts": []}
        if not isinstance(data, dict):
            return {"schema_version": 1, "jobs": {}, "alerts": []}
        data.setdefault("jobs", {})
        data.setdefault("alerts", [])
        return data

    def _save(self, state: dict[str, Any]) -> None:
        _atomic_write_json(self.state_path, state)

    def _sanitize_error(self, error_reason: str) -> str:
        report = self.boundary.check(error_reason or "unknown_error", location="watchdog:error")
        return report.sanitized_text[:300]

    def record_success(self, job_id: str) -> dict[str, Any]:
        state = self._load()
        entry = state["jobs"].setdefault(job_id, {"state": "ENABLED", "consecutive_failures": 0})
        if entry.get("state") != "DISABLED":
            entry["state"] = "ENABLED"
            entry["consecutive_failures"] = 0
            entry["last_success_at"] = _utcnow_iso()
        self._save(state)
        return dict(entry)

    def record_failure(self, job_id: str, error_reason: str) -> dict[str, Any]:
        state = self._load()
        safe_error = self._sanitize_error(error_reason)
        now = _utcnow_iso()
        entry = state["jobs"].setdefault(job_id, {"state": "ENABLED", "consecutive_failures": 0})
        failures = int(entry.get("consecutive_failures", 0)) + 1
        entry["consecutive_failures"] = failures
        entry["last_failure_at"] = now
        entry["last_error"] = safe_error
        tripped = False
        if failures >= self.max_consecutive_failures and entry.get("state") != "DISABLED":
            entry["state"] = "DISABLED"
            entry["disabled_at"] = now
            tripped = True
            state["alerts"].append(
                {
                    "at": now,
                    "job_id": job_id,
                    "event": "CIRCUIT_BREAKER_DISABLED",
                    "consecutive_failures": failures,
                    "reason": safe_error,
                }
            )
            state["alerts"] = state["alerts"][-50:]
        self._save(state)
        return {**entry, "tripped": tripped}

    def reset(self, job_id: str) -> dict[str, Any]:
        state = self._load()
        now = _utcnow_iso()
        entry = {
            "state": "ENABLED",
            "consecutive_failures": 0,
            "last_error": None,
            "disabled_at": None,
            "reset_at": now,
        }
        state["jobs"][job_id] = entry
        state["alerts"].append(
            {
                "at": now,
                "job_id": job_id,
                "event": "CIRCUIT_BREAKER_RESET",
            }
        )
        state["alerts"] = state["alerts"][-50:]
        self._save(state)
        return {"job_id": job_id, **entry}

    def get_state(self, job_id: str) -> dict[str, Any]:
        state = self._load()
        return dict(state["jobs"].get(job_id, {"state": "ENABLED", "consecutive_failures": 0}))

    def disabled_jobs(self) -> list[str]:
        state = self._load()
        return sorted(job_id for job_id, info in state["jobs"].items() if info.get("state") == "DISABLED")


@dataclass(frozen=True)
class CanaryReport:
    status: Literal["GREEN", "RED"]
    checked_at: str
    checks: tuple[dict[str, Any], ...]
    failing_checks: tuple[str, ...]
    privacy_blocks: int
    active_proposals: int
    disabled_jobs: tuple[str, ...]
    telegram_summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "checked_at": self.checked_at,
            "checks": list(self.checks),
            "failing_checks": list(self.failing_checks),
            "privacy_blocks": self.privacy_blocks,
            "active_proposals": self.active_proposals,
            "disabled_jobs": list(self.disabled_jobs),
            "telegram_summary": self.telegram_summary,
        }


class HealthWatchdog:
    """Deterministic read-only health checker and canary summary builder."""

    def __init__(
        self,
        vault: Path,
        *,
        max_consecutive_failures: int = 3,
        heartbeat_max_age_seconds: int = 3600,
    ) -> None:
        self.vault = vault.resolve()
        self.heartbeat_max_age_seconds = heartbeat_max_age_seconds
        self.breaker = JobCircuitBreaker(self.vault, max_consecutive_failures=max_consecutive_failures)
        self.snapshots = SnapshotManager(self.vault)

    def _count_active_proposals(self) -> int:
        promo_dir = self.vault / "memory" / "promotions"
        if not promo_dir.exists():
            return 0
        count = 0
        for path in promo_dir.glob("*.md"):
            raw = path.read_text(encoding="utf-8")
            if raw.startswith("---\n"):
                parts = raw.split("---\n", 2)
                if len(parts) == 3:
                    meta = yaml.safe_load(parts[1]) or {}
                    if isinstance(meta, dict) and str(meta.get("status", "")).casefold() in {"proposed", "pending"}:
                        count += 1
        return count

    def _count_privacy_blocks(self) -> int:
        q_dir = self.vault / "inbox" / "quarantine"
        if not q_dir.exists():
            return 0
        total = 0
        for path in q_dir.glob("*.md"):
            raw = path.read_text(encoding="utf-8")
            if raw.startswith("---\n"):
                parts = raw.split("---\n", 2)
                if len(parts) == 3:
                    meta = yaml.safe_load(parts[1]) or {}
                    if isinstance(meta, dict):
                        total += int(meta.get("privacy_redactions", 0))
        return total

    def check(
        self,
        *,
        heartbeats: dict[str, Path] | None = None,
        release_json: Path | None = None,
    ) -> CanaryReport:
        checks: list[dict[str, Any]] = []
        failing: list[str] = []

        # 1. Vault directory health.
        memory_dir = self.vault / "memory"
        vault_ok = self.vault.is_dir() and memory_dir.is_dir()
        checks.append({"name": "vault_health", "ok": vault_ok, "detail": "ok" if vault_ok else "memory dir missing"})
        if not vault_ok:
            failing.append("vault_health")

        # 2. Active manifest integrity check.
        integrity = self.snapshots.verify_integrity()
        checks.append({"name": "active_manifest_integrity", "ok": integrity.valid, "detail": integrity.message})
        if not integrity.valid:
            failing.append("active_manifest_integrity")

        # 3. Optional read-only external release JSON check.
        if release_json is not None:
            if not release_json.is_file():
                checks.append({"name": "release_json", "ok": False, "detail": f"missing: {release_json}"})
                failing.append("release_json")
            else:
                try:
                    parsed = json.loads(release_json.read_text(encoding="utf-8"))
                    ok = isinstance(parsed, dict)
                    checks.append({"name": "release_json", "ok": ok, "detail": "valid_json" if ok else "non_object_json"})
                    if not ok:
                        failing.append("release_json")
                except json.JSONDecodeError:
                    checks.append({"name": "release_json", "ok": False, "detail": "invalid_json"})
                    failing.append("release_json")

        # 4. Heartbeat freshness checks.
        now = time.time()
        for name, hb_path in sorted((heartbeats or {}).items()):
            if not hb_path.is_file():
                checks.append({"name": f"heartbeat:{name}", "ok": False, "detail": f"missing: {hb_path}"})
                failing.append(f"heartbeat:{name}")
                continue
            age = int(max(0.0, now - hb_path.stat().st_mtime))
            fresh = age <= self.heartbeat_max_age_seconds
            checks.append({"name": f"heartbeat:{name}", "ok": fresh, "detail": f"age_s={age}"})
            if not fresh:
                failing.append(f"heartbeat:{name}")

        # 5. Circuit breaker check.
        disabled = self.breaker.disabled_jobs()
        cb_ok = not disabled
        checks.append(
            {
                "name": "circuit_breaker",
                "ok": cb_ok,
                "detail": "all_enabled" if cb_ok else f"disabled={disabled}",
            }
        )
        if not cb_ok:
            failing.append("circuit_breaker")

        status: Literal["GREEN", "RED"] = "GREEN" if not failing else "RED"
        privacy_blocks = self._count_privacy_blocks()
        active_proposals = self._count_active_proposals()

        icon = "🟢" if status == "GREEN" else "🔴"
        fail_part = f" | fail: {', '.join(failing)}" if failing else ""
        summary = (
            f"{icon} AI-Memory-Hub Canary: {status} | "
            f"proposals={active_proposals} privacy_redactions={privacy_blocks} "
            f"disabled_jobs={len(disabled)}{fail_part}"
        )

        return CanaryReport(
            status=status,
            checked_at=_utcnow_iso(),
            checks=tuple(checks),
            failing_checks=tuple(failing),
            privacy_blocks=privacy_blocks,
            active_proposals=active_proposals,
            disabled_jobs=tuple(disabled),
            telegram_summary=summary,
        )
