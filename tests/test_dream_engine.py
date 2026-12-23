from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import yaml

from ai_memory_hub.dream import DreamEngine
from ai_memory_hub.snapshots import SnapshotManager


def _write_record(
    vault: Path,
    rel_path: str,
    *,
    record_id: str,
    record_type: str = "episodic",
    title: str,
    body: str = "Verified at src/ai_memory_hub/policy_lint.py:12.",
    updated: str | None = None,
    extra_meta: dict | None = None,
) -> Path:
    meta = {
        "id": record_id,
        "type": record_type,
        "created": updated or date.today().isoformat(),
        "updated": updated or date.today().isoformat(),
        "source_type": "episode",
        "source_agent": "codex",
        "source_reference": "src/ai_memory_hub/policy_lint.py:12",
        "author": "codex",
        "confidence": 0.9,
        "verification_status": "verified",
        "project": "Hermes",
        "tags": ["codex"],
    }
    if record_type == "semantic":
        meta["knowledge_type"] = "verified_fact"
        meta["status"] = "active"
    if extra_meta:
        meta.update(extra_meta)
    header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"---\n{header}\n---\n\n# {title}\n\n{body}\n", encoding="utf-8")
    return target


def test_dream_promotes_only_proposed_at_min_evidence_and_skips_untrusted(tmp_path: Path):
    vault = tmp_path / "vault"
    # 3 independent cited episodic records -> should produce 1 PROPOSED candidate.
    for i in range(1, 4):
        _write_record(
            vault,
            f"memory/episodic/2026/08/ep-{i}.md",
            record_id=f"EP-20260810-00{i}",
            title="Always validate execution lease before BingX submit",
            extra_meta={"pattern_key": "lease-before-submit"},
        )

    # Quarantine & untrusted records must NEVER be counted.
    _write_record(
        vault,
        "inbox/quarantine/bad-1.md",
        record_id="EP-20260810-901",
        title="Quarantined untrusted claim",
        extra_meta={"pattern_key": "quarantine-only"},
    )
    for i in range(1, 4):
        _write_record(
            vault,
            f"memory/episodic/2026/08/ep-untrusted-{i}.md",
            record_id=f"EP-20260810-80{i}",
            title="Untrusted repeating pattern",
            extra_meta={"pattern_key": "untrusted-pattern", "trust_level": "untrusted"},
        )

    engine = DreamEngine(vault)
    report = engine.run(min_evidence=3)
    assert report["zero_llm"] is True
    assert report["snapshot_id"] is not None
    assert report["skipped_untrusted"] >= 3
    assert len(report["proposed_candidates"]) == 1
    cand = report["proposed_candidates"][0]
    assert cand["status"] == "proposed"
    assert cand["pattern_key"] == "lease-before-submit"
    assert len(cand["sources"]) == 3

    # Running dream again deduplicates against the existing proposed candidate.
    second = engine.run(min_evidence=3)
    assert len(second["proposed_candidates"]) == 0
    assert any(d["pattern_key"] == "lease-before-submit" for d in second["suppressed_duplicate"])

    # Rejecting suppresses future re-proposal.
    mgr = SnapshotManager(vault)
    mgr.reject_candidate(cand["id"], reason="Already covered elsewhere")
    third = engine.run(min_evidence=3)
    assert len(third["proposed_candidates"]) == 0
    assert any(s["pattern_key"] == "lease-before-submit" for s in third["suppressed_rejected"])


def test_dream_respects_privacy_boundary_and_pinned_staleness_protection(tmp_path: Path):
    vault = tmp_path / "vault"
    secret = "sk-ant-api03-DreamLeakTestSecretValue1234567890"
    for i in range(1, 4):
        _write_record(
            vault,
            f"memory/episodic/2026/08/ep-sec-{i}.md",
            record_id=f"EP-20260811-00{i}",
            title=f"Secret leak pattern {secret}",
            extra_meta={"pattern_key": "secret-pattern"},
        )

    old_date = (date.today() - timedelta(days=120)).isoformat()
    _write_record(
        vault,
        "memory/semantic/sem-stale.md",
        record_id="SEM-STALE-001",
        record_type="semantic",
        title="Old unpinned rule",
        updated=old_date,
        extra_meta={"pinned": False},
    )
    _write_record(
        vault,
        "memory/semantic/sem-pinned.md",
        record_id="SEM-PIN-001",
        record_type="semantic",
        title="Old pinned invariant",
        updated=old_date,
        extra_meta={"pinned": True},
    )

    report = DreamEngine(vault).run(min_evidence=3, stale_days=90)
    assert len(report["proposed_candidates"]) == 0
    assert len(report["blocked_by_privacy"]) == 1
    assert "DreamLeakTestSecretValue" not in json.dumps(report)

    archive_ids = {item["id"] for item in report["archive_candidates"]}
    assert "SEM-STALE-001" in archive_ids
    assert "SEM-PIN-001" not in archive_ids


def test_dream_reads_trusted_raw_jsonl_audit_files(tmp_path: Path):
    vault = tmp_path / "vault"
    raw_dir = vault / "raw"
    raw_dir.mkdir(parents=True)
    jsonl = raw_dir / "audit.jsonl"
    lines = [
        {"id": "AUD-1", "statement": "Reconcile orphan orders before retry", "pattern_key": "reconcile-before-retry", "source_reference": "src/exec.py:10"},
        {"id": "AUD-2", "statement": "Reconcile orphan orders before retry", "pattern_key": "reconcile-before-retry", "source_reference": "src/exec.py:20"},
        {"id": "AUD-3", "statement": "Reconcile orphan orders before retry", "pattern_key": "reconcile-before-retry", "source_reference": "src/exec.py:30"},
        {"id": "AUD-BAD", "statement": "Spoofed entry", "pattern_key": "spoof", "trust_level": "untrusted", "source_reference": "src/exec.py:40"},
    ]
    jsonl.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

    report = DreamEngine(vault).run(min_evidence=3, dry_run=True)
    assert report["dry_run"] is True
    assert report["snapshot_id"] is None
    assert len(report["proposed_candidates"]) == 1
    assert report["proposed_candidates"][0]["pattern_key"] == "reconcile-before-retry"
    assert report["skipped_untrusted"] == 1
