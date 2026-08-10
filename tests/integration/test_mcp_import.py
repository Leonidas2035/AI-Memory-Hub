import pytest
import asyncio
from pathlib import Path

from ai_memory_hub.config import Settings
from ai_memory_hub.mcp.server import create_server
from ai_memory_hub.service import MemoryService

def test_mcp_dependency_failure_is_explicit():
    try:
        app=create_server()
    except RuntimeError as exc:
        assert "optional" in str(exc)
    else:
        assert app is not None


def test_mcp_task_writes_are_immediately_searchable(tmp_path: Path):
    service = MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    app = create_server(service)
    metadata = {
        "project": "AI-Memory-Hub", "status": "active", "priority": "low", "tags": ["mcp"],
        "source_type": "test", "source_agent": "pytest", "source_reference": "mcp-regression",
        "author": "pytest", "confidence": 1.0, "verification_status": "verified",
    }
    created = asyncio.run(app.call_tool("task_create", {
        "memory_id": "TASK-MCP-SMOKE-20260810", "title": "End-to-end MCP smoke test",
        "body": "MCP create immediate search", "metadata": metadata,
    }))
    assert created.is_error is False
    found = asyncio.run(app.call_tool("memory_search", {"query": "TASK-MCP-SMOKE-20260810"}))
    assert found.structured_content["result"][0]["id"] == "TASK-MCP-SMOKE-20260810"
    updated = asyncio.run(app.call_tool("task_update", {
        "memory_id": "TASK-MCP-SMOKE-20260810", "metadata": {"status": "done"},
        "body": "MCP update immediate search",
    }))
    assert updated.is_error is False
    found_updated = asyncio.run(app.call_tool("memory_search", {"query": "MCP update immediate search"}))
    assert found_updated.structured_content["result"][0]["id"] == "TASK-MCP-SMOKE-20260810"
    fetched = asyncio.run(app.call_tool("memory_get", {"memory_id": "TASK-MCP-SMOKE-20260810"}))
    assert fetched.structured_content["result"]["metadata"]["status"] == "done"
