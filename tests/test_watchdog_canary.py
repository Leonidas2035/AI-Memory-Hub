from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml

from ai_memory_hub.snapshots import SnapshotManager
from ai_memory_hub.watchdog import HealthWatchdog, JobCircuitBreaker


def _init_clean_vault(vault: Path) -> Path:
    sem = vault / "memory" / "semantic" / "sem-ok.md"
    sem.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "id": "SEM-OK-001",
        "type": "semantic",
        "knowledge_type": "verified_fact",
        "created": "2026-08-10",
        "updated": "2026-08-10",
        "source_type": "document",
        "source_agent": "pytest",
        "source_reference": "src/ai_memory_hub/watchdog.py:1",
        "author": "pytest",
        "confidence": 1.0,
        "verification_status": "verified",
        "status": "active",
        "project": "AI-Memory-Hub",
        "tags": ["test"],
    }
    sem.write_text(f"---\n{yaml.safe_dump(meta, sort_keys=False).strip()}\n---\n\n# OK Rule\n\nClean.\n", encoding="utf-8")
    SnapshotManager(vault).update_active_manifest()
    return sem


def test_circuit_breaker_trips_persists_sanitizes_and_resets(tmp_path: Path):
    vault = tmp_path / "vault"
    cb = JobCircuitBreaker(vault, max_consecutive_failures=3)
    secret = "ghp_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"

    r1 = cb.record_failure("dream_job", f"boom {secret}")
    r2 = cb.record_failure("dream_job", "boom 2")
    assert r1["state"] == "ENABLED" and r1["tripped"] is False
    assert r2["state"] == "ENABLED" and r2["tripped"] is False

    r3 = cb.record_failure("dream_job", f"boom 3 {secret}")
    assert r3["state"] == "DISABLED" and r3["tripped"] is True
    assert "AbCdEfGhIjKlMnOpQrStUvWxYz" not in r3["last_error"]

    # Persists across reload.
    reloaded = JobCircuitBreaker(vault, max_consecutive_failures=3)
    assert reloaded.disabled_jobs() == ["dream_job"]
    assert reloaded.get_state("dream_job")["state"] == "DISABLED"

    # Explicit operator reset restores ENABLED.
    reset = reloaded.reset("dream_job")
    assert reset["state"] == "ENABLED"
    assert reloaded.disabled_jobs() == []


def test_watchdog_green_tamper_red_stale_heartbeat_red_and_cli(tmp_path: Path):
    vault = tmp_path / "vault"
    sem = _init_clean_vault(vault)

    hb = tmp_path / "hb.txt"
    hb.write_text("ok", encoding="utf-8")
    rel = tmp_path / "release.json"
    rel.write_text(json.dumps({"release": "v1"}), encoding="utf-8")

    wd = HealthWatchdog(vault, heartbeat_max_age_seconds=300)
    green = wd.check(heartbeats={"dream": hb}, release_json=rel)
    assert green.status == "GREEN"
    assert "🟢" in green.telegram_summary
    assert green.failing_checks == ()

    # Stale heartbeat turns Canary RED.
    old = time.time() - 900
    os.utime(hb, (old, old))
    stale = wd.check(heartbeats={"dream": hb}, release_json=rel)
    assert stale.status == "RED"
    assert "heartbeat:dream" in stale.failing_checks
    assert "🔴" in stale.telegram_summary

    # Restore heartbeat freshness, then tamper with active manifest target -> RED.
    now = time.time()
    os.utime(hb, (now, now))
    sem.write_text(sem.read_text(encoding="utf-8") + "\nTAMPER\n", encoding="utf-8")
    tampered = wd.check(heartbeats={"dream": hb}, release_json=rel)
    assert tampered.status == "RED"
    assert "active_manifest_integrity" in tampered.failing_checks

    # CLI watchdog check exits 1 on RED.
    cli = subprocess.run(
        [
            sys.executable,
            "-m",
            "ai_memory_hub.cli",
            "--vault",
            str(vault),
            "watchdog",
            "check",
            "--heartbeat",
            f"dream={hb}",
            "--release-json",
            str(rel),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli.returncode == 1
    assert json.loads(cli.stdout)["status"] == "RED"
