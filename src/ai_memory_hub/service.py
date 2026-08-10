from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from ai_memory_hub.config import Settings
from ai_memory_hub.models.records import MemoryRecord, ValidationError, now_date
from ai_memory_hub.search.sqlite_index import SQLiteIndex
from ai_memory_hub.storage.markdown import MarkdownStore

TYPE_DIRECTORIES = {"episodic": "memory/episodic", "semantic": "memory/semantic", "decision": "memory/decisions", "task": "memory/tasks", "project-state": "memory/project-state", "research": "memory/research", "entity": "memory/entities", "promotion-candidate": "memory/promotions", "short-term": ".runtime/short-term"}


class MemoryService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings.from_env()
        self.store = MarkdownStore(self.settings.vault_path)
        self.index = SQLiteIndex(self.settings.index_path)

    def health(self) -> dict[str, Any]:
        return {"status": "ok", "vault": str(self.settings.vault_path), "index_exists": self.settings.index_path.exists(), "canonical_store": "markdown+git"}

    def reindex(self) -> dict[str, Any]:
        return {"indexed": self.index.rebuild(self.store), "index": str(self.settings.index_path)}

    def search_memory(self, query: str, project: str | None = None, memory_types: Iterable[str] | None = None, tags: Iterable[str] | None = None, limit: int = 10):
        weights = {"lexical": self.settings.lexical_weight, "recency": self.settings.recency_weight, "project": self.settings.project_weight, "type": self.settings.type_weights or {}}
        return [result.__dict__ for result in self.index.search(query, project, memory_types, tags, min(limit, self.settings.max_results), weights)]

    def get(self, memory_id: str) -> dict[str, Any] | None:
        record = self.store.find_by_id(memory_id)
        return None if not record else {"id": record.id, "path": record.path, "title": record.title, "body": record.body, "metadata": record.metadata}

    def create(self, relative_path: str, metadata: dict[str, Any], title: str, body: str) -> dict[str, Any]:
        record = MemoryRecord.create(metadata, title, body)
        written = self.store.write(relative_path, record)
        self.index.upsert(written, self.store)
        return {"id": written.id, "path": written.path}

    def update(self, memory_id: str, metadata: dict[str, Any] | None = None, title: str | None = None, body: str | None = None) -> dict[str, Any]:
        old = self.store.find_by_id(memory_id)
        if not old:
            raise ValidationError(f"unknown memory id: {memory_id}")
        new_metadata = dict(old.metadata); new_metadata.update(metadata or {}); new_metadata["id"] = memory_id; new_metadata["updated"] = now_date()
        record = MemoryRecord.create(new_metadata, title if title is not None else old.title, body if body is not None else old.body)
        written = self.store.write(old.path or "", record, allow_existing_id_at=old.path)
        self.index.upsert(written, self.store)
        return {"id": written.id, "path": written.path}

    def create_typed(self, record_type: str, memory_id: str, title: str, body: str, metadata: dict[str, Any]) -> dict[str, Any]:
        directory = TYPE_DIRECTORIES.get(record_type)
        if not directory: raise ValidationError("unsupported record type")
        path = f"{directory}/{memory_id.lower()}.md"
        metadata = {**metadata, "id": memory_id, "type": record_type}
        return self.create(path, metadata, title, body)
