"""STDIO MCP boundary. Requires the optional `mcp` dependency."""
from __future__ import annotations

from typing import Any

from ai_memory_hub.service import MemoryService
from ai_memory_hub.lifecycle import LifecycleService


def create_server(service: MemoryService | None = None):
    try:
        from mcp.server.fastmcp import FastMCP
    except ModuleNotFoundError:
        try:
            # MCP SDK 2.x renamed the high-level server from FastMCP to
            # MCPServer while retaining the tool decorator and stdio run API.
            from mcp.server import MCPServer as FastMCP
        except ImportError as exc:
            raise RuntimeError("MCP support is optional; install with `pip install -e '.[mcp]'`") from exc
    service = service or MemoryService()
    lifecycle = LifecycleService(service)
    app = FastMCP("ai-memory-hub")

    @app.tool()
    def memory_health() -> dict[str, Any]: return service.health()
    @app.tool()
    def memory_reindex() -> dict[str, Any]: return service.reindex()
    @app.tool()
    def memory_validate() -> dict[str, Any]:
        bad=[]; total=0
        for path in service.store.iter_markdown_files():
            try: service.store.parse(path.relative_to(service.store.vault)); total += 1
            except Exception as exc: bad.append({"path": str(path), "error": str(exc)})
        return {"valid": not bad, "records": total, "failures": bad}
    @app.tool()
    def memory_search(query: str, project: str | None = None, memory_types: list[str] | None = None, tags: list[str] | None = None, limit: int = 10) -> list[dict[str, Any]]:
        return service.search_memory(query, project, memory_types, tags, limit)
    @app.tool()
    def memory_get(memory_id: str) -> dict[str, Any] | None: return service.get(memory_id)
    @app.tool()
    def memory_create(path: str, metadata: dict[str, Any], title: str, body: str) -> dict[str, Any]: return service.create(path, metadata, title, body)
    @app.tool()
    def memory_update(memory_id: str, metadata: dict[str, Any] | None = None, title: str | None = None, body: str | None = None) -> dict[str, Any]: return service.update(memory_id, metadata, title, body)
    @app.tool()
    def memory_link(memory_id: str, related_id: str) -> dict[str, Any]:
        item = service.get(memory_id)
        if not item: raise ValueError("memory not found")
        links = list(item["metadata"].get("related_memory", []))
        if related_id not in links: links.append(related_id)
        return service.update(memory_id, {"related_memory": links})
    def typed(kind: str, memory_id: str, title: str, body: str, metadata: dict[str, Any]) -> dict[str, Any]: return service.create_typed(kind, memory_id, title, body, metadata)
    @app.tool()
    def episode_create(memory_id: str, title: str, body: str, metadata: dict[str, Any]) -> dict[str, Any]: return typed("episodic", memory_id, title, body, metadata)
    @app.tool()
    def semantic_create(memory_id: str, title: str, body: str, metadata: dict[str, Any]) -> dict[str, Any]: return typed("semantic", memory_id, title, body, metadata)
    @app.tool()
    def decision_create(memory_id: str, title: str, body: str, metadata: dict[str, Any]) -> dict[str, Any]: return typed("decision", memory_id, title, body, metadata)
    @app.tool()
    def task_create(memory_id: str, title: str, body: str, metadata: dict[str, Any]) -> dict[str, Any]: return typed("task", memory_id, title, body, metadata)
    @app.tool()
    def task_update(memory_id: str, metadata: dict[str, Any] | None = None, title: str | None = None, body: str | None = None) -> dict[str, Any]: return service.update(memory_id, metadata, title, body)
    @app.tool()
    def project_get_state(project: str) -> dict[str, Any] | None: return service.get(f"PRJ-{project.upper().replace('-', '')}")
    @app.tool()
    def project_update_state(project: str, body: str) -> dict[str, Any]: return service.update(f"PRJ-{project.upper().replace('-', '')}", body=body)
    @app.tool()
    def memory_promote(memory_id: str, semantic_id: str, title: str, body: str, metadata: dict[str, Any]) -> dict[str, Any]:
        source = service.get(memory_id)
        if not source: raise ValueError("source memory not found")
        metadata.setdefault("sources", [memory_id]); metadata.setdefault("related_memory", [memory_id])
        return typed("semantic", semantic_id, title, body, metadata)
    @app.tool()
    def session_start(project: str, objective: str, agent: str = "codex", metadata: dict[str, Any] | None = None,
                      external_session_reference: str | None = None, model: str | None = None) -> dict[str, Any]:
        return lifecycle.session_start(project, objective, agent, metadata, external_session_reference, model)
    @app.tool()
    def session_record_event(session_id: str, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        return lifecycle.session_record_event(session_id, event_type, data)
    @app.tool()
    def session_get(session_id: str) -> dict[str, Any]:
        return lifecycle.session_get(session_id)
    @app.tool()
    def session_complete(session_id: str, status: str = "completed", force_episode: bool = False,
                         generate_candidates: bool = True, sync_project_state: bool = True) -> dict[str, Any]:
        return lifecycle.session_complete(session_id, status=status, force_episode=force_episode,
                                          generate_candidates=generate_candidates, sync_project_state=sync_project_state)
    @app.tool()
    def promotion_candidates(project: str | None = None) -> list[dict[str, Any]]:
        return lifecycle.list_candidates(project)
    @app.tool()
    def promotion_review(candidate_id: str) -> dict[str, Any]:
        return lifecycle.promotion_review(candidate_id)
    @app.tool()
    def promotion_apply(candidate_id: str, semantic_id: str | None = None, approve: bool = False) -> dict[str, Any]:
        return lifecycle.promotion_apply(candidate_id, semantic_id=semantic_id, approve=approve)
    @app.tool()
    def project_state_preview_update(session_id: str) -> dict[str, Any]:
        session = lifecycle._load(session_id)
        return {"session_id": session_id, "delta": lifecycle.generate_project_state_delta(session, "pending-episode").__dict__}
    @app.tool()
    def context_build(project: str, query: str, limits: dict[str, int] | None = None) -> dict[str, Any]:
        return lifecycle.build_context_bundle(project, query, limits)
    return app


def main() -> None:
    create_server().run(transport="stdio")

if __name__ == "__main__": main()
