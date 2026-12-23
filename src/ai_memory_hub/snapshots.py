"""SHA-256 sidecar snapshots, active integrity manifest, and fail-closed rollback."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from ai_memory_hub.models.records import MemoryRecord, ValidationError
from ai_memory_hub.policy_lint import PolicyLinter
from ai_memory_hub.privacy_boundary import DEFAULT_PRIVACY_BOUNDARY, PrivacyBoundary
from ai_memory_hub.storage.markdown import MarkdownStore

ACTIVE_MANIFEST_REL = "memory/active_manifest.sha256.json"
SNAPSHOTS_REL = ".runtime/snapshots"
GOVERNANCE_PATCHES_REL = ".runtime/governance_patches"
_SNAPSHOT_ID_RE = re.compile(r"^SNAP-[A-Za-z0-9_-]+$")


class IntegrityError(ValidationError):
    """Raised when active manifest or snapshot integrity verification fails."""

    def __init__(self, message: str, report: "IntegrityReport | None" = None) -> None:
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class IntegrityReport:
    valid: bool
    manifest_path: str
    manifest_exists: bool
    checked_files: int
    drifted_files: tuple[str, ...]
    missing_files: tuple[str, ...]
    unexpected_files: tuple[str, ...]
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "manifest_path": self.manifest_path,
            "manifest_exists": self.manifest_exists,
            "checked_files": self.checked_files,
            "drifted_files": list(self.drifted_files),
            "missing_files": list(self.missing_files),
            "unexpected_files": list(self.unexpected_files),
            "message": self.message,
        }


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _today_iso() -> str:
    return date.today().isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".snap-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_bytes(target, encoded)


def is_active_or_pinned(record: MemoryRecord) -> bool:
    """Return True if a record belongs in the canonical active integrity manifest."""
    meta = record.metadata
    if meta.get("pinned") is True:
        return True
    record_type = record.type
    if record_type not in {"semantic", "decision"}:
        return False
    status = str(meta.get("status", "")).strip().casefold()
    verification = str(meta.get("verification_status", "")).strip().casefold()
    if status in {"active", "promoted"}:
        return True
    if status in {"proposed", "pending", "rejected", "deprecated", "superseded"}:
        return False
    return verification in {"accepted", "verified"}


class SnapshotManager:
    """Manages immutable SHA-256 vault snapshots and the active rules manifest."""

    def __init__(self, vault: Path, *, boundary: PrivacyBoundary | None = None) -> None:
        self.vault = vault.resolve()
        self.boundary = boundary or DEFAULT_PRIVACY_BOUNDARY
        self.store = MarkdownStore(self.vault, boundary=self.boundary)
        self.snapshots_root = self.vault / SNAPSHOTS_REL
        self.manifest_path = self.vault / ACTIVE_MANIFEST_REL
        self.governance_patches_dir = self.vault / GOVERNANCE_PATCHES_REL

    def _iter_managed_files(self) -> list[Path]:
        return sorted(self.store.iter_markdown_files())

    def _next_snapshot_id(self) -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.snapshots_root.mkdir(parents=True, exist_ok=True)
        existing = [p.name for p in self.snapshots_root.iterdir() if p.is_dir() and p.name.startswith(f"SNAP-{stamp}-")]
        seq = len(existing) + 1
        candidate = f"SNAP-{stamp}-{seq:03d}"
        while (self.snapshots_root / candidate).exists():
            seq += 1
            candidate = f"SNAP-{stamp}-{seq:03d}"
        return candidate

    def _snapshot_dir(self, snapshot_id: str) -> Path:
        if not _SNAPSHOT_ID_RE.match(snapshot_id):
            raise ValidationError(f"invalid snapshot id: {snapshot_id!r}")
        resolved = (self.snapshots_root / snapshot_id).resolve()
        try:
            resolved.relative_to(self.snapshots_root.resolve())
        except ValueError as exc:
            raise ValidationError("snapshot path escapes snapshots root") from exc
        return resolved

    def create_snapshot(self, *, reason: str = "manual") -> dict[str, Any]:
        """Create an immutable SHA-256 snapshot of all managed markdown files."""
        snapshot_id = self._next_snapshot_id()
        snap_dir = self._snapshot_dir(snapshot_id)
        files_dir = snap_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)

        file_hashes: dict[str, str] = {}
        for path in self._iter_managed_files():
            rel = path.relative_to(self.vault).as_posix()
            data = path.read_bytes()
            file_hashes[rel] = sha256_bytes(data)
            dest = files_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

        manifest = {
            "snapshot_id": snapshot_id,
            "created_at": _utcnow_iso(),
            "reason": reason,
            "file_count": len(file_hashes),
            "files": file_hashes,
        }
        _atomic_write_json(snap_dir / "manifest.json", manifest)
        return manifest

    def list_snapshots(self) -> list[dict[str, Any]]:
        if not self.snapshots_root.exists():
            return []
        items: list[dict[str, Any]] = []
        for snap_dir in sorted(self.snapshots_root.iterdir()):
            manifest_file = snap_dir / "manifest.json"
            if snap_dir.is_dir() and manifest_file.is_file():
                items.append(json.loads(manifest_file.read_text(encoding="utf-8")))
        return items

    def update_active_manifest(self) -> dict[str, Any]:
        """Recompute and atomically write memory/active_manifest.sha256.json."""
        entries: dict[str, dict[str, Any]] = {}
        for path in self._iter_managed_files():
            rel = path.relative_to(self.vault).as_posix()
            try:
                record = self.store.parse(rel)
            except ValidationError:
                continue
            if not is_active_or_pinned(record):
                continue
            entries[rel] = {
                "id": record.id,
                "type": record.type,
                "pinned": bool(record.metadata.get("pinned", False)),
                "status": str(record.metadata.get("status", "")),
                "sha256": sha256_file(path),
            }

        manifest = {
            "schema_version": 1,
            "generated_at": _utcnow_iso(),
            "file_count": len(entries),
            "files": {k: v["sha256"] for k, v in sorted(entries.items())},
            "records": {k: entries[k] for k in sorted(entries)},
        }
        _atomic_write_json(self.manifest_path, manifest)
        return manifest

    def verify_integrity(self) -> IntegrityReport:
        """Compare disk files against memory/active_manifest.sha256.json (fail-closed)."""
        if not self.manifest_path.is_file():
            return IntegrityReport(
                valid=False,
                manifest_path=ACTIVE_MANIFEST_REL,
                manifest_exists=False,
                checked_files=0,
                drifted_files=(),
                missing_files=(),
                unexpected_files=(),
                message="active integrity manifest is missing",
            )

        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        expected: dict[str, str] = manifest.get("files") or {}
        drifted: list[str] = []
        missing: list[str] = []

        for rel, expected_hash in sorted(expected.items()):
            disk_path = (self.vault / rel).resolve()
            try:
                disk_path.relative_to(self.vault)
            except ValueError:
                drifted.append(rel)
                continue
            if not disk_path.is_file():
                missing.append(rel)
                continue
            actual_hash = sha256_file(disk_path)
            if actual_hash != expected_hash:
                drifted.append(rel)

        unexpected: list[str] = []
        for path in self._iter_managed_files():
            rel = path.relative_to(self.vault).as_posix()
            if rel in expected:
                continue
            try:
                record = self.store.parse(rel)
            except ValidationError:
                continue
            if is_active_or_pinned(record):
                unexpected.append(rel)

        valid = not drifted and not missing and not unexpected
        if valid:
            msg = f"integrity verified ({len(expected)} active/pinned files match manifest)"
        else:
            parts = []
            if drifted:
                parts.append(f"drifted={drifted}")
            if missing:
                parts.append(f"missing={missing}")
            if unexpected:
                parts.append(f"unexpected={unexpected}")
            msg = "integrity check failed: " + ", ".join(parts)

        return IntegrityReport(
            valid=valid,
            manifest_path=ACTIVE_MANIFEST_REL,
            manifest_exists=True,
            checked_files=len(expected),
            drifted_files=tuple(drifted),
            missing_files=tuple(missing),
            unexpected_files=tuple(unexpected),
            message=msg,
        )

    def _verify_against_latest_snapshot(self) -> IntegrityReport:
        snapshots = self.list_snapshots()
        if not snapshots:
            return IntegrityReport(
                valid=False,
                manifest_path=SNAPSHOTS_REL,
                manifest_exists=False,
                checked_files=0,
                drifted_files=(),
                missing_files=(),
                unexpected_files=(),
                message="no snapshot or active manifest exists to verify current vault state",
            )
        latest = snapshots[-1]
        expected: dict[str, str] = latest.get("files") or {}
        drifted: list[str] = []
        missing: list[str] = []
        for rel, expected_hash in sorted(expected.items()):
            disk_path = self.vault / rel
            if not disk_path.is_file():
                missing.append(rel)
            elif sha256_file(disk_path) != expected_hash:
                drifted.append(rel)
        current_rels = {p.relative_to(self.vault).as_posix() for p in self._iter_managed_files()}
        unexpected = sorted(current_rels - set(expected.keys()))
        valid = not drifted and not missing and not unexpected
        msg = (
            f"integrity verified against latest snapshot {latest['snapshot_id']}"
            if valid
            else f"integrity check failed against {latest['snapshot_id']}: drifted={drifted}, missing={missing}, unexpected={unexpected}"
        )
        return IntegrityReport(
            valid=valid,
            manifest_path=f"{SNAPSHOTS_REL}/{latest['snapshot_id']}/manifest.json",
            manifest_exists=True,
            checked_files=len(expected),
            drifted_files=tuple(drifted),
            missing_files=tuple(missing),
            unexpected_files=tuple(unexpected),
            message=msg,
        )

    def rollback(self, snapshot_id: str) -> dict[str, Any]:
        """Restore a snapshot atomically, aborting fail-closed on unauthorized drift."""
        snap_dir = self._snapshot_dir(snapshot_id)
        manifest_file = snap_dir / "manifest.json"
        if not manifest_file.is_file():
            raise ValidationError(f"unknown snapshot: {snapshot_id}")

        # Verify current vault integrity BEFORE touching any file.
        if self.manifest_path.is_file():
            current_report = self.verify_integrity()
        else:
            current_report = self._verify_against_latest_snapshot()

        if not current_report.valid:
            raise IntegrityError(
                f"rollback aborted due to unauthorized drift: {current_report.message}",
                report=current_report,
            )

        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        expected_files: dict[str, str] = manifest.get("files") or {}
        files_dir = snap_dir / "files"

        # Verify snapshot backup payloads themselves before mutating the vault.
        for rel, expected_hash in sorted(expected_files.items()):
            backup_file = files_dir / rel
            if not backup_file.is_file():
                raise IntegrityError(f"rollback aborted: snapshot backup missing file {rel}")
            if sha256_file(backup_file) != expected_hash:
                raise IntegrityError(f"rollback aborted: snapshot backup checksum mismatch for {rel}")

        # Restore files atomically.
        restored: list[str] = []
        for rel in sorted(expected_files):
            backup_file = files_dir / rel
            target = self.store.resolve_safe(rel, writable=True)
            _atomic_write_bytes(target, backup_file.read_bytes())
            restored.append(rel)

        # Remove managed markdown files added after the target snapshot.
        removed: list[str] = []
        for path in self._iter_managed_files():
            rel = path.relative_to(self.vault).as_posix()
            if rel not in expected_files:
                path.unlink()
                removed.append(rel)

        new_manifest = self.update_active_manifest()
        return {
            "rolled_back_to": snapshot_id,
            "restored_files": restored,
            "removed_files": removed,
            "active_manifest_files": new_manifest["file_count"],
        }

    # --- Operator Memory Governance Operations ---

    def list_records(self, *, status: str | None = None) -> list[dict[str, Any]]:
        """List managed vault records optionally filtered by proposed|active|rejected|pinned."""
        wanted = status.strip().casefold() if status else None
        results: list[dict[str, Any]] = []
        for path in self._iter_managed_files():
            rel = path.relative_to(self.vault).as_posix()
            try:
                record = self.store.parse(rel)
            except ValidationError:
                continue
            meta = record.metadata
            rec_status = str(meta.get("status", "")).casefold()
            pinned = bool(meta.get("pinned", False))
            if wanted == "pinned" and not pinned:
                continue
            elif wanted == "proposed" and not (rec_status in {"proposed", "pending"} and record.type == "promotion-candidate"):
                continue
            elif wanted == "rejected" and rec_status != "rejected":
                continue
            elif wanted == "active" and not is_active_or_pinned(record):
                continue
            results.append(
                {
                    "id": record.id,
                    "type": record.type,
                    "title": record.title,
                    "path": rel,
                    "status": meta.get("status"),
                    "verification_status": meta.get("verification_status"),
                    "pinned": pinned,
                    "updated": str(meta.get("updated", "")),
                    "project": meta.get("project"),
                }
            )
        return sorted(results, key=lambda item: item["id"])

    def approve_candidate(
        self,
        candidate_id: str,
        *,
        target_governance_patch: bool = False,
        semantic_id: str | None = None,
    ) -> dict[str, Any]:
        """Approve a proposed candidate -> active rule (or DEV governance patch)."""
        candidate = self.store.find_by_id(candidate_id)
        if not candidate or candidate.type != "promotion-candidate":
            raise ValidationError(f"promotion candidate not found: {candidate_id}")

        current_status = str(candidate.metadata.get("status", "")).casefold()
        if current_status == "rejected":
            raise ValidationError(f"cannot approve rejected candidate: {candidate_id}")
        if current_status in {"promoted", "active"}:
            raise ValidationError(f"candidate already approved: {candidate_id}")

        # 1. Fail-closed privacy boundary check before snapshot/promotion.
        privacy_report = self.store.check_record_privacy(candidate, location=candidate.path or candidate_id)
        if not privacy_report.allowed:
            raise ValidationError(self.boundary.format_rejection_message(privacy_report))

        # 2. Fail-closed policy lint check on the vault (no blocking violations/conflicts).
        linter = PolicyLinter(self.vault, boundary=self.boundary)
        lint_report = linter.lint(strict_citations=False)
        blocking_privacy = [v for v in lint_report.privacy_violations if v.get("severity") == "block"]
        blocking_conflicts = [c for c in lint_report.policy_conflicts if c.severity == "block"]
        if blocking_privacy or blocking_conflicts:
            details = [v.get("rule_id", "PRIVACY") for v in blocking_privacy] + [c.rule_id for c in blocking_conflicts]
            raise ValidationError(f"approval blocked by policy/privacy lint: {', '.join(details)}")

        # 3. Take pre-mutation SHA-256 snapshot.
        snapshot = self.create_snapshot(reason=f"pre-approve:{candidate_id}")

        target_name = str(candidate.metadata.get("target_doc", "")).casefold()
        tags = {str(t).casefold() for t in (candidate.metadata.get("tags") or [])}
        is_governance_patch = (
            target_governance_patch
            or "ai_core_memory" in target_name
            or "trading_doctrine" in target_name
            or "governance-patch" in tags
        )

        if is_governance_patch:
            self.governance_patches_dir.mkdir(parents=True, exist_ok=True)
            patch_path = self.governance_patches_dir / f"{candidate_id.lower()}-governance-patch.md"
            patch_content = (
                f"# DEV Governance Patch Proposal: {candidate_id}\n\n"
                f"- Generated: {_utcnow_iso()}\n"
                f"- Snapshot: {snapshot['snapshot_id']}\n"
                f"- Target: {candidate.metadata.get('target_doc') or 'AI_CORE_MEMORY'}\n"
                f"- Status: proposed_dev_patch (external repos NOT modified)\n\n"
                f"## Title\n\n{candidate.title}\n\n"
                f"## Content\n\n{candidate.body.rstrip()}\n"
            )
            patch_report = self.boundary.check(patch_content, location=str(patch_path))
            if not patch_report.allowed:
                raise ValidationError(self.boundary.format_rejection_message(patch_report))
            _atomic_write_bytes(patch_path, patch_content.encode("utf-8"))

            updated_cand_meta = {
                **candidate.metadata,
                "status": "approved_patch",
                "updated": _today_iso(),
                "governance_patch_path": patch_path.relative_to(self.vault).as_posix(),
            }
            updated_cand = MemoryRecord.create(updated_cand_meta, candidate.title, candidate.body)
            self.store.write(candidate.path or "", updated_cand, allow_existing_id_at=candidate.path)
            manifest = self.update_active_manifest()
            return {
                "approved": True,
                "mode": "governance_patch",
                "candidate_id": candidate_id,
                "snapshot_id": snapshot["snapshot_id"],
                "patch_path": patch_path.relative_to(self.vault).as_posix(),
                "active_manifest_files": manifest["file_count"],
            }

        # Promote proposed candidate -> active semantic rule.
        if not semantic_id:
            existing_sem = [
                p.stem.upper()
                for p in (self.vault / "memory" / "semantic").rglob("*.md")
                if p.name != "README.md"
            ] if (self.vault / "memory" / "semantic").exists() else []
            seq = len(existing_sem) + 1
            semantic_id = f"SEM-RULE-{seq:03d}"
            while self.store.find_by_id(semantic_id) is not None:
                seq += 1
                semantic_id = f"SEM-RULE-{seq:03d}"

        sem_meta = {
            "id": semantic_id,
            "type": "semantic",
            "knowledge_type": candidate.metadata.get("knowledge_type", "verified_fact"),
            "created": _today_iso(),
            "updated": _today_iso(),
            "source_type": "promotion",
            "source_agent": "operator",
            "source_reference": candidate_id,
            "author": "operator",
            "confidence": candidate.metadata.get("confidence", 0.9),
            "verification_status": "verified",
            "status": "active",
            "project": candidate.metadata.get("project", "AI-Memory-Hub"),
            "tags": list(candidate.metadata.get("tags") or []),
            "related_memory": [candidate_id],
            "sources": list(candidate.metadata.get("sources") or [candidate_id]),
            "pattern_key": candidate.metadata.get("pattern_key"),
            "pattern_fingerprint": candidate.metadata.get("pattern_fingerprint"),
        }
        sem_path = f"memory/semantic/{semantic_id.lower()}.md"
        sem_record = MemoryRecord.create(sem_meta, candidate.title, candidate.body)
        written = self.store.write(sem_path, sem_record)

        updated_cand_meta = {
            **candidate.metadata,
            "status": "promoted",
            "updated": _today_iso(),
            "semantic_id": semantic_id,
        }
        updated_cand = MemoryRecord.create(updated_cand_meta, candidate.title, candidate.body)
        self.store.write(candidate.path or "", updated_cand, allow_existing_id_at=candidate.path)

        manifest = self.update_active_manifest()
        return {
            "approved": True,
            "mode": "active_rule",
            "candidate_id": candidate_id,
            "semantic_id": written.id,
            "semantic_path": written.path,
            "snapshot_id": snapshot["snapshot_id"],
            "active_manifest_files": manifest["file_count"],
        }

    def reject_candidate(self, candidate_id: str, *, reason: str) -> dict[str, Any]:
        """Mark a candidate rejected with reason and fingerprint to suppress re-proposal."""
        if not reason or not reason.strip():
            raise ValidationError("rejection reason is required")
        candidate = self.store.find_by_id(candidate_id)
        if not candidate or candidate.type != "promotion-candidate":
            raise ValidationError(f"promotion candidate not found: {candidate_id}")

        report = self.boundary.check(reason, location=f"reject:{candidate_id}")
        if not report.allowed:
            raise ValidationError(self.boundary.format_rejection_message(report))

        snapshot = self.create_snapshot(reason=f"pre-reject:{candidate_id}")
        fingerprint = candidate.metadata.get("pattern_fingerprint") or sha256_bytes(
            candidate.title.strip().casefold().encode("utf-8")
        )
        updated_meta = {
            **candidate.metadata,
            "status": "rejected",
            "updated": _today_iso(),
            "rejection_reason": reason.strip(),
            "rejected_at": _utcnow_iso(),
            "pattern_fingerprint": fingerprint,
        }
        body = candidate.body.rstrip() + f"\n\n## Rejection\n\n- Reason: {reason.strip()}\n- Fingerprint: `{fingerprint}`\n"
        updated = MemoryRecord.create(updated_meta, candidate.title, body)
        self.store.write(candidate.path or "", updated, allow_existing_id_at=candidate.path)
        manifest = self.update_active_manifest()
        return {
            "rejected": True,
            "candidate_id": candidate_id,
            "reason": reason.strip(),
            "pattern_fingerprint": fingerprint,
            "snapshot_id": snapshot["snapshot_id"],
            "active_manifest_files": manifest["file_count"],
        }

    def set_pinned(self, record_id: str, *, pinned: bool) -> dict[str, Any]:
        """Toggle pinned invariant flag with pre-mutation snapshot and manifest update."""
        record = self.store.find_by_id(record_id)
        if not record:
            raise ValidationError(f"record not found: {record_id}")
        snapshot = self.create_snapshot(reason=f"pre-{'pin' if pinned else 'unpin'}:{record_id}")
        updated_meta = {
            **record.metadata,
            "pinned": bool(pinned),
            "updated": _today_iso(),
        }
        updated = MemoryRecord.create(updated_meta, record.title, record.body)
        self.store.write(record.path or "", updated, allow_existing_id_at=record.path)
        manifest = self.update_active_manifest()
        return {
            "record_id": record_id,
            "pinned": bool(pinned),
            "snapshot_id": snapshot["snapshot_id"],
            "active_manifest_files": manifest["file_count"],
        }
