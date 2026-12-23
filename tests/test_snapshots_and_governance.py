from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from ai_memory_hub.config import Settings
from ai_memory_hub.mcp.server import create_server
from ai_memory_hub.models.records import ValidationError
from ai_memory_hub.service import MemoryService
from ai_memory_hub.snapshots import ACTIVE_MANIFEST_REL, IntegrityError, SnapshotManager


def _write_md(
    vault: Path,
    rel_path: str,
    *,
    record_id: str,
    record_type: str = "promotion-candidate",
    title: str = "Deterministic Rule",
    body: str = "Evidence: src/ai_memory_hub/snapshots.py:10",
    extra_meta: dict | None = None,
) -> Path:
    meta = {
        "id": record_id,
        "type": record_type,
        "created": "2026-08-10",
        "updated": "2026-08-10",
        "source_type": "dream",
        "source_agent": "hermes_dream",
        "source_reference": "src/ai_memory_hub/snapshots.py:10",
        "author": "hermes_dream",
        "confidence": 0.9,
        "verification_status": "pending" if record_type == "promotion-candidate" else "verified",
        "status": "proposed" if record_type == "promotion-candidate" else "active",
        "project": "AI-Memory-Hub",
        "tags": ["rule"],
    }
    if record_type == "semantic":
        meta["knowledge_type"] = "verified_fact"
    if extra_meta:
        meta.update(extra_meta)
    header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"---\n{header}\n---\n\n# {title}\n\n{body}\n", encoding="utf-8")
    return target


def test_approve_manifest_update_and_clean_rollback(tmp_path: Path):
    vault = tmp_path / "vault"
    _write_md(vault, "memory/promotions/cand-001.md", record_id="CAND-20260810-001", title="Single Writer Rule")
    mgr = SnapshotManager(vault)

    # Approve creates snapshot -> promotes proposed -> active -> updates active_manifest.sha256.json.
    approved = mgr.approve_candidate("CAND-20260810-001")
    assert approved["approved"] is True
    assert approved["mode"] == "active_rule"
    assert (vault / ACTIVE_MANIFEST_REL).is_file()
    assert mgr.verify_integrity().valid is True

    active_items = mgr.list_records(status="active")
    assert any(item["id"] == approved["semantic_id"] for item in active_items)

    # Clean rollback restores state before approve and refreshes manifest.
    rb = mgr.rollback(approved["snapshot_id"])
    assert rb["rolled_back_to"] == approved["snapshot_id"]
    assert not (vault / approved["semantic_path"]).exists()
    assert mgr.verify_integrity().valid is True


def test_verify_integrity_and_rollback_abort_fail_closed_on_tamper(tmp_path: Path):
    vault = tmp_path / "vault"
    _write_md(vault, "memory/promotions/cand-002.md", record_id="CAND-20260810-002", title="Hard Stop Required")
    mgr = SnapshotManager(vault)
    approved = mgr.approve_candidate("CAND-20260810-002")
    sem_file = vault / approved["semantic_path"]

    # Out-of-band tampering of an active rule.
    tampered_text = sem_file.read_text(encoding="utf-8") + "\nTAMPERED LINE\n"
    sem_file.write_text(tampered_text, encoding="utf-8")

    integrity = mgr.verify_integrity()
    assert integrity.valid is False
    assert approved["semantic_path"] in integrity.drifted_files

    # Rollback MUST abort fail-closed and perform ZERO file mutations.
    with pytest.raises(IntegrityError, match="unauthorized drift"):
        mgr.rollback(approved["snapshot_id"])
    assert "TAMPERED LINE" in sem_file.read_text(encoding="utf-8")

    # CLI verify-integrity exits 1 on tamper.
    res = subprocess.run(
        [sys.executable, "-m", "ai_memory_hub.cli", "--vault", str(vault), "mem", "verify-integrity", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 1
    payload = json.loads(res.stdout)
    assert payload["valid"] is False
    assert approved["semantic_path"] in payload["drifted_files"]


def test_reject_pin_unpin_and_governance_patch_export(tmp_path: Path):
    vault = tmp_path / "vault"
    _write_md(
        vault,
        "memory/promotions/cand-rej.md",
        record_id="CAND-20260810-010",
        title="Rejected Pattern",
    )
    _write_md(
        vault,
        "memory/promotions/cand-patch.md",
        record_id="CAND-20260810-011",
        title="Trading Doctrine Update",
        extra_meta={"target_doc": "AI_CORE_MEMORY.md"},
    )
    _write_md(
        vault,
        "memory/semantic/sem-inv.md",
        record_id="SEM-INV-001",
        record_type="semantic",
        title="Core Invariant",
    )
    mgr = SnapshotManager(vault)

    # Reject writes reason + fingerprint and prevents approval.
    rej = mgr.reject_candidate("CAND-20260810-010", reason="Insufficient out-of-sample evidence")
    assert rej["rejected"] is True
    assert rej["pattern_fingerprint"]
    assert any(i["id"] == "CAND-20260810-010" for i in mgr.list_records(status="rejected"))
    with pytest.raises(ValidationError, match="rejected"):
        mgr.approve_candidate("CAND-20260810-010")

    # Governance patch export writes under .runtime/governance_patches/ instead of external repos.
    patch_res = mgr.approve_candidate("CAND-20260810-011", target_governance_patch=True)
    assert patch_res["mode"] == "governance_patch"
    assert (vault / patch_res["patch_path"]).is_file()

    # Pin / unpin updates pinned flag and manifest.
    mgr.set_pinned("SEM-INV-001", pinned=True)
    assert any(i["id"] == "SEM-INV-001" for i in mgr.list_records(status="pinned"))
    assert mgr.verify_integrity().valid is True

    mgr.set_pinned("SEM-INV-001", pinned=False)
    assert not any(i["id"] == "SEM-INV-001" for i in mgr.list_records(status="pinned"))
    assert mgr.verify_integrity().valid is True


def test_mcp_exposes_readonly_verify_integrity_only(tmp_path: Path):
    vault = tmp_path / "vault"
    _write_md(vault, "memory/semantic/sem-1.md", record_id="SEM-1", record_type="semantic")
    mgr = SnapshotManager(vault)
    mgr.update_active_manifest()

    service = MemoryService(Settings(vault, vault / ".runtime/index/db.sqlite3"))
    app = create_server(service)
    res = asyncio.run(app.call_tool("memory_verify_integrity", {}))
    assert res.structured_content["valid"] is True
