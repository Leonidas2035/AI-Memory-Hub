"""Typed single-owner handoff protocol persisted as JSON + Obsidian Markdown."""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from ai_memory_hub.models.records import MemoryRecord, ValidationError
from ai_memory_hub.privacy_boundary import DEFAULT_PRIVACY_BOUNDARY, PrivacyBoundary
from ai_memory_hub.storage.markdown import MarkdownStore

HANDOFFS_REL = "memory/handoffs"
_CITATION_REF_RE = re.compile(
    r"(?i)(?:\b[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.[A-Za-z0-9]{1,8}(?::\d+|#L\d+)?\b"
    r"|\b(?:commit(?:_sha)?|snapshot_id|evidence_ref)\s*[:=]\s*\S+"
    r"|\b[0-9a-f]{7,40}\b"
    r"|\bPR\s*#\d+\b"
    r"|\b(?:EP|DEC|SEM|SES|OBS|RES|HYP|SNAP|CAND)-\d{4}[A-Za-z0-9_-]*\b)"
)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _today_iso() -> str:
    return date.today().isoformat()


@dataclass(frozen=True)
class HandoffRecord:
    handoff_id: str
    owner: str
    active_branch: str
    head_sha: str
    repo_name: str
    passing_tests: tuple[str, ...]
    open_blockers: tuple[str, ...]
    do_not_touch: tuple[str, ...]
    next_slice: str
    citations: tuple[str, ...]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "handoff_id": self.handoff_id,
            "owner": self.owner,
            "active_branch": self.active_branch,
            "head_sha": self.head_sha,
            "repo_name": self.repo_name,
            "passing_tests": list(self.passing_tests),
            "open_blockers": list(self.open_blockers),
            "do_not_touch": list(self.do_not_touch),
            "next_slice": self.next_slice,
            "citations": list(self.citations),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HandoffRecord":
        if not isinstance(data, dict):
            raise ValidationError("handoff payload must be a JSON object")
        required = ("handoff_id", "owner", "active_branch", "head_sha", "repo_name", "next_slice", "created_at")
        for key in required:
            val = data.get(key)
            if not isinstance(val, str) or not val.strip():
                raise ValidationError(f"missing or empty required handoff field: {key}")

        def _str_tuple(field: str) -> tuple[str, ...]:
            raw = data.get(field)
            if raw is None:
                return ()
            if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
                raise ValidationError(f"handoff field {field!r} must be a list of strings")
            return tuple(x.strip() for x in raw if x.strip())

        citations = _str_tuple("citations")
        if not citations or not any(_CITATION_REF_RE.search(c) for c in citations):
            raise ValidationError("handoff requires at least one concrete primary-source citation")

        return cls(
            handoff_id=data["handoff_id"].strip(),
            owner=data["owner"].strip(),
            active_branch=data["active_branch"].strip(),
            head_sha=data["head_sha"].strip(),
            repo_name=data["repo_name"].strip(),
            passing_tests=_str_tuple("passing_tests"),
            open_blockers=_str_tuple("open_blockers"),
            do_not_touch=_str_tuple("do_not_touch"),
            next_slice=data["next_slice"].strip(),
            citations=citations,
            created_at=data["created_at"].strip(),
        )


def _atomic_write_text(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".handoff-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


class HandoffManager:
    """Creates, lists, and validates typed single-owner handoff records."""

    def __init__(self, vault: Path, *, boundary: PrivacyBoundary | None = None) -> None:
        self.vault = vault.resolve()
        self.boundary = boundary or DEFAULT_PRIVACY_BOUNDARY
        self.store = MarkdownStore(self.vault, boundary=self.boundary)
        self.handoffs_dir = self.vault / HANDOFFS_REL

    def _next_id(self) -> str:
        day = _today_iso().replace("-", "")
        pattern = re.compile(rf"^HO-{day}-(\d+)$", re.IGNORECASE)
        existing = (
            [int(m.group(1)) for p in self.handoffs_dir.glob("*.json") if (m := pattern.match(p.stem))]
            if self.handoffs_dir.exists()
            else []
        )
        return f"HO-{day}-{max(existing, default=0) + 1:03d}"

    def _to_markdown_record(self, record: HandoffRecord) -> MemoryRecord:
        def _bullets(values: tuple[str, ...]) -> str:
            return "\n".join(f"- {v}" for v in values) if values else "- None."

        body = "\n\n".join(
            [
                f"## Ownership\n\n- Owner: `{record.owner}`\n- Repo: `{record.repo_name}`\n- Branch: `{record.active_branch}`\n- Head SHA: `{record.head_sha}`\n- Created: `{record.created_at}`",
                f"## Next Slice\n\n{record.next_slice}",
                f"## Passing Tests\n\n{_bullets(record.passing_tests)}",
                f"## Open Blockers\n\n{_bullets(record.open_blockers)}",
                f"## Do Not Touch\n\n{_bullets(record.do_not_touch)}",
                f"## Citations\n\n{_bullets(record.citations)}",
            ]
        )
        meta = {
            "id": record.handoff_id,
            "type": "entity",
            "entity_type": "handoff",
            "created": _today_iso(),
            "updated": _today_iso(),
            "source_type": "handoff",
            "source_agent": record.owner,
            "source_reference": record.citations[0],
            "author": record.owner,
            "confidence": 1.0,
            "verification_status": "verified",
            "project": record.repo_name,
            "tags": ["handoff", record.repo_name],
            "owner": record.owner,
            "active_branch": record.active_branch,
            "head_sha": record.head_sha,
            "repo_name": record.repo_name,
        }
        title = f"Handoff {record.handoff_id} ({record.repo_name} @ {record.active_branch})"
        return MemoryRecord.create(meta, title, body)

    def create(
        self,
        *,
        owner: str,
        repo_name: str,
        active_branch: str,
        head_sha: str,
        next_slice: str,
        passing_tests: Iterable[str] = (),
        open_blockers: Iterable[str] = (),
        do_not_touch: Iterable[str] = (),
        citations: Iterable[str] = (),
        handoff_id: str | None = None,
    ) -> dict[str, Any]:
        hid = (handoff_id or self._next_id()).strip()
        payload = {
            "handoff_id": hid,
            "owner": owner,
            "active_branch": active_branch,
            "head_sha": head_sha,
            "repo_name": repo_name,
            "passing_tests": list(passing_tests),
            "open_blockers": list(open_blockers),
            "do_not_touch": list(do_not_touch),
            "next_slice": next_slice,
            "citations": list(citations),
            "created_at": _utcnow_iso(),
        }
        record = HandoffRecord.from_dict(payload)
        json_text = json.dumps(record.to_dict(), ensure_ascii=False, indent=2) + "\n"

        # Fail-closed PrivacyBoundary check on JSON payload before writing.
        report = self.boundary.check(json_text, location=f"{HANDOFFS_REL}/{hid.lower()}.json", project=record.repo_name)
        if not report.allowed:
            raise ValidationError(self.boundary.format_rejection_message(report))

        md_record = self._to_markdown_record(record)
        md_rel = f"{HANDOFFS_REL}/{hid.lower()}.md"
        # Write Markdown via MarkdownStore (enforces PrivacyBoundary + duplicate ID check).
        written_md = self.store.write(md_rel, md_record)
        json_path = self.store.resolve_safe(f"{HANDOFFS_REL}/{hid.lower()}.json", writable=True)
        _atomic_write_text(json_path, json_text)

        return {
            **record.to_dict(),
            "json_path": json_path.relative_to(self.vault).as_posix(),
            "markdown_path": written_md.path,
        }

    def _load_json_files(self) -> list[tuple[Path, dict[str, Any]]]:
        if not self.handoffs_dir.exists():
            return []
        loaded: list[tuple[Path, dict[str, Any]]] = []
        for path in sorted(self.handoffs_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict):
                loaded.append((path, data))
        return loaded

    def latest(self, repo_name: str | None = None) -> dict[str, Any] | None:
        matches: list[tuple[str, str, Path, dict[str, Any]]] = []
        for path, data in self._load_json_files():
            if repo_name and str(data.get("repo_name", "")).casefold() != repo_name.casefold():
                continue
            matches.append((str(data.get("created_at", "")), str(data.get("handoff_id", "")), path, data))
        if not matches:
            return None
        matches.sort(key=lambda item: (item[0], item[1]))
        _, _, path, data = matches[-1]
        record = HandoffRecord.from_dict(data)
        return {
            **record.to_dict(),
            "json_path": path.relative_to(self.vault).as_posix(),
        }

    def validate(self, file_or_id: str) -> dict[str, Any]:
        candidate = Path(file_or_id)
        if not candidate.is_file():
            candidate = self.handoffs_dir / f"{file_or_id.lower()}.json"
        if not candidate.is_file():
            raise ValidationError(f"handoff not found: {file_or_id}")
        raw = candidate.read_text(encoding="utf-8")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"invalid JSON in handoff {candidate}: {exc}") from exc
        record = HandoffRecord.from_dict(data)
        privacy_report = self.boundary.check(raw, location=str(candidate), project=record.repo_name)
        if not privacy_report.allowed:
            raise ValidationError(self.boundary.format_rejection_message(privacy_report))
        return {
            "valid": True,
            "handoff_id": record.handoff_id,
            "repo_name": record.repo_name,
            "owner": record.owner,
            "file": str(candidate),
        }
