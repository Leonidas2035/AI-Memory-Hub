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
