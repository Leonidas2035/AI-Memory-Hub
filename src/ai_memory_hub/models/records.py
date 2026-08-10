from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

ALLOWED_TYPES = {"short-term", "episodic", "semantic", "decision", "task", "project-state", "research", "entity"}
KNOWLEDGE_TYPES = {"verified_fact", "decision", "assumption", "hypothesis", "inference", "deprecated_knowledge"}
TASK_STATUSES = {"backlog", "ready", "active", "blocked", "review", "done", "cancelled"}


class ValidationError(ValueError):
    pass


def now_date() -> str:
    return date.today().isoformat()


def validate_metadata(metadata: dict[str, Any], expected_type: str | None = None) -> None:
    record_type = metadata.get("type")
    if record_type not in ALLOWED_TYPES:
        raise ValidationError(f"unknown or missing type: {record_type!r}")
    if expected_type and record_type != expected_type:
        raise ValidationError(f"expected type {expected_type!r}, got {record_type!r}")
    for key in ("id", "created", "updated"):
        if not metadata.get(key):
            raise ValidationError(f"missing required field: {key}")
    if record_type != "short-term":
        for key in ("source_type", "source_agent", "source_reference", "author", "confidence", "verification_status"):
            if key not in metadata:
                raise ValidationError(f"missing provenance field: {key}")
    confidence = metadata.get("confidence")
    if confidence is not None and not isinstance(confidence, (int, float)):
        raise ValidationError("confidence must be numeric")
    if record_type == "semantic" and metadata.get("knowledge_type") not in KNOWLEDGE_TYPES:
        raise ValidationError("semantic notes require a valid knowledge_type")
    if record_type == "task" and metadata.get("status") not in TASK_STATUSES:
        raise ValidationError("tasks require a valid status")


@dataclass
class MemoryRecord:
    metadata: dict[str, Any]
    title: str
    body: str
    path: str | None = None

    @property
    def id(self) -> str:
        return str(self.metadata["id"])

    @property
    def type(self) -> str:
        return str(self.metadata["type"])

    @classmethod
    def create(cls, metadata: dict[str, Any], title: str, body: str) -> "MemoryRecord":
        metadata = dict(metadata)
        today = now_date()
        metadata.setdefault("created", today)
        metadata.setdefault("updated", today)
        validate_metadata(metadata)
        return cls(metadata, title, body)


@dataclass(frozen=True)
class SearchResult:
    id: str
    path: str
    title: str
    type: str
    score: float
    snippet: str
    updated: str
    provenance: dict[str, Any] = field(default_factory=dict)
