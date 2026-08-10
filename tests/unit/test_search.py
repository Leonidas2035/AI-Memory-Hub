from pathlib import Path
from ai_memory_hub.config import Settings
from ai_memory_hub.service import MemoryService

def make_metadata(id, project, tags):
    return {"id":id,"type":"semantic","knowledge_type":"verified_fact","created":"2026-08-10","updated":"2026-08-10","source_type":"document","source_agent":"human","source_reference":"test","author":"human","confidence":1.0,"verification_status":"verified","project":project,"tags":tags}

def test_search_filters(tmp_path: Path):
    svc=MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    svc.create("memory/semantic/mcp.md", make_metadata("SEM-MCP-001", "AI-Memory-Hub", ["mcp"]), "MCP", "MCP search supports lexical retrieval")
    svc.create("memory/semantic/trade.md", make_metadata("SEM-TRADE-001", "QuantumEdge", ["market"]), "Market", "market data research")
    assert [x["id"] for x in (svc.reindex() and svc.search_memory("MCP"))] == ["SEM-MCP-001"]
    assert svc.search_memory("market", project="AI-Memory-Hub") == []
    assert svc.search_memory("market", tags=["market"])[0]["id"] == "SEM-TRADE-001"


def task_metadata(id: str, *, status: str = "active"):
    return {
        "id": id, "type": "task", "created": "2026-08-10", "updated": "2026-08-10",
        "source_type": "test", "source_agent": "pytest", "source_reference": "regression",
        "author": "pytest", "confidence": 1.0, "verification_status": "verified",
        "project": "AI-Memory-Hub", "status": status, "priority": "low", "tags": ["mcp"],
    }


def test_literal_fts_queries_are_safe(tmp_path: Path):
    svc = MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    svc.create(
        "memory/tasks/task-mcp-smoke-20260810.md",
        task_metadata("TASK-MCP-SMOKE-20260810"),
        "End-to-end MCP smoke test",
        "project: AI-Memory-Hub; Alice's \"quoted string\" (parentheses); пам'ять проєкту",
    )
    svc.reindex()
    for query in (
        "End-to-end MCP smoke test", "TASK-MCP-SMOKE-20260810", "AI-Memory-Hub",
        "project: AI-Memory-Hub", "Alice's", '"quoted string"', "(parentheses)",
        "пам'ять проєкту",
    ):
        assert [result["id"] for result in svc.search_memory(query)] == ["TASK-MCP-SMOKE-20260810"]


def test_create_is_immediately_searchable(tmp_path: Path):
    svc = MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    svc.create("memory/tasks/task-create.md", task_metadata("TASK-CREATE-001"), "Created", "immediately searchable")
    assert [result["id"] for result in svc.search_memory("immediately searchable")] == ["TASK-CREATE-001"]


def test_update_is_immediately_searchable(tmp_path: Path):
    svc = MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    svc.create("memory/tasks/task-update.md", task_metadata("TASK-UPDATE-001"), "Before", "initial content")
    svc.update("TASK-UPDATE-001", metadata={"status": "done"}, body="updated searchable status done")
    assert [result["id"] for result in svc.search_memory("updated searchable status done")] == ["TASK-UPDATE-001"]
