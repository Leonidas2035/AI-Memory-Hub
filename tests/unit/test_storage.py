from pathlib import Path
import pytest
from ai_memory_hub.models.records import MemoryRecord, ValidationError
from ai_memory_hub.storage.markdown import MarkdownStore

def metadata(memory_id="SEM-TEST-001", **extra):
    return {"id": memory_id,"type":"semantic","knowledge_type":"verified_fact","created":"2026-08-10","updated":"2026-08-10","source_type":"document","source_agent":"human","source_reference":"test","author":"human","confidence":1.0,"verification_status":"verified", **extra}

def test_create_parse_and_duplicate(tmp_path: Path):
    store=MarkdownStore(tmp_path); record=MemoryRecord.create(metadata(), "Unicode Київ", "MCP durable memory")
    saved=store.write("memory/semantic/test.md", record)
    assert saved.title == "Unicode Київ"
    with pytest.raises(ValidationError, match="duplicate"): store.write("memory/semantic/other.md", record)

def test_rejects_path_escape_and_invalid_metadata(tmp_path: Path):
    store=MarkdownStore(tmp_path)
    with pytest.raises(ValidationError): store.resolve_safe("../outside-vault.md", writable=True)
    with pytest.raises(ValidationError): MemoryRecord.create({"id":"bad","type":"semantic"}, "bad", "bad")

def test_rejects_secret_like_content(tmp_path: Path):
    store=MarkdownStore(tmp_path); record=MemoryRecord.create(metadata(), "Secret", "api_key: abcdefghijklmnopqrstuvwxyz")
    with pytest.raises(ValidationError, match="secret"): store.write("memory/semantic/test.md", record)
