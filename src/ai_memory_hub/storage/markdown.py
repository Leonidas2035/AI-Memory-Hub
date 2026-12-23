from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

import yaml

from ai_memory_hub.models.records import MemoryRecord, ValidationError, validate_metadata
from ai_memory_hub.privacy_boundary import BoundaryReport, DEFAULT_PRIVACY_BOUNDARY, PrivacyBoundary

ALLOWED_ROOTS = ("memory", "inbox", "archive", ".runtime/short-term")
SECRET_PATTERN = re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}")


class MarkdownStore:
    def __init__(self, vault: Path, *, boundary: PrivacyBoundary | None = None):
        self.vault = vault.resolve()
        self.boundary = boundary or DEFAULT_PRIVACY_BOUNDARY

    def check_record_privacy(
        self,
        record: MemoryRecord,
        *,
        location: str | None = None,
        strict_shared_boundary: bool | None = None,
    ) -> BoundaryReport:
        content = self.serialize(record)
        project = record.metadata.get("project")
        return self.boundary.check(
            content,
            location=location or record.path or record.id,
            strict_shared_boundary=bool(strict_shared_boundary) if strict_shared_boundary is not None else False,
            project=str(project) if project is not None else None,
        )

    def resolve_safe(self, relative_path: str | Path, *, writable: bool = False) -> Path:
        path = (self.vault / relative_path).resolve()
        try:
            relative = path.relative_to(self.vault).as_posix()
        except ValueError as exc:
            raise ValidationError("path escapes vault") from exc
        if writable and not any(relative == root or relative.startswith(root + "/") for root in ALLOWED_ROOTS):
            raise ValidationError(f"writes are not allowed in {relative!r}")
        return path

    def parse(self, path: str | Path) -> MemoryRecord:
        full_path = self.resolve_safe(path)
        raw = full_path.read_text(encoding="utf-8")
        if not raw.startswith("---\n"):
            raise ValidationError(f"missing YAML frontmatter: {path}")
        try:
            _, yaml_text, remainder = raw.split("---\n", 2)
            metadata = yaml.safe_load(yaml_text) or {}
        except (ValueError, yaml.YAMLError) as exc:
            raise ValidationError(f"invalid YAML in {path}") from exc
        if not isinstance(metadata, dict):
            raise ValidationError("frontmatter must be a mapping")
        validate_metadata(metadata)
        lines = remainder.lstrip("\n").splitlines()
        title = ""
        if lines and lines[0].startswith("# "):
            title = lines[0][2:].strip()
            body = "\n".join(lines[1:]).lstrip("\n")
        else:
            body = remainder.lstrip("\n")
        return MemoryRecord(metadata, title, body, full_path.relative_to(self.vault).as_posix())

    def serialize(self, record: MemoryRecord) -> str:
        validate_metadata(record.metadata)
        header = yaml.safe_dump(record.metadata, allow_unicode=True, sort_keys=False).strip()
        return f"---\n{header}\n---\n\n# {record.title}\n\n{record.body.rstrip()}\n"

    def find_by_id(self, memory_id: str) -> MemoryRecord | None:
        for path in self.iter_markdown_files():
            try:
                record = self.parse(path)
            except ValidationError:
                continue
            if record.id == memory_id:
                return record
        return None

    def iter_markdown_files(self):
        for root in ("memory",):
            directory = self.vault / root
            if directory.exists():
                for path in directory.rglob("*.md"):
                    # Directory navigation notes are human-facing, not memory objects.
                    if path.name != "README.md":
                        yield path

    def write(self, relative_path: str | Path, record: MemoryRecord, *, allow_existing_id_at: str | None = None) -> MemoryRecord:
        target = self.resolve_safe(relative_path, writable=True)
        report = self.check_record_privacy(record, location=str(relative_path))
        if not report.allowed:
            raise ValidationError(PrivacyBoundary.format_rejection_message(report))
        existing = self.find_by_id(record.id)
        if existing and existing.path != allow_existing_id_at:
            raise ValidationError(f"duplicate memory id: {record.id}")
        target.parent.mkdir(parents=True, exist_ok=True)
        content = self.serialize(record)
        fd, temp_name = tempfile.mkstemp(prefix=".memory-", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, target)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        return self.parse(target.relative_to(self.vault))
