from pathlib import Path
import pytest
from ai_memory_hub.config import Settings
from ai_memory_hub.models.records import ValidationError
from ai_memory_hub.service import MemoryService

def test_missing_index_empty_and_update(tmp_path: Path):
    svc=MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    assert svc.search_memory("anything") == []
    with pytest.raises(ValidationError): svc.update("NOPE")
