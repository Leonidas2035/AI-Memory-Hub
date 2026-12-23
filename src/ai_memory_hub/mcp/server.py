"""STDIO MCP boundary. Requires the optional `mcp` dependency."""
from __future__ import annotations

from typing import Any

from ai_memory_hub.service import MemoryService
from ai_memory_hub.lifecycle import LifecycleService
from ai_memory_hub.market_research import MarketResearchService
from ai_memory_hub.market.structured import BinanceMarketDataProvider, ParquetMarketStore, QuantEvidenceService
from ai_memory_hub.handoff import HandoffManager
from ai_memory_hub.snapshots import SnapshotManager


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
    market = MarketResearchService(service)
    quant = QuantEvidenceService(service, ParquetMarketStore(service.settings.vault_path / "data/market"))
    app = FastMCP("ai-memory-hub")

    @app.tool()
    def memory_health() -> dict[str, Any]: return service.health()
    @app.tool()
    def memory_reindex() -> dict[str, Any]: return service.reindex()
    @app.tool()
    def memory_validate() -> dict[str, Any]:
        bad=[]; total=0
        for path in service.store.iter_markdown_files():
            rel = path.relative_to(service.store.vault)
            try:
                record = service.store.parse(rel)
                report = service.store.check_record_privacy(record, location=rel.as_posix())
                if not report.allowed:
                    bad.append({"path": str(path), "error": service.store.boundary.format_rejection_message(report), "violations": [v.to_dict() for v in report.violations]})
                else:
                    total += 1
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
    def context_build(project: str, query: str, limits: dict[str, int] | None = None, symbol: str | None = None,
                      market: str | None = None, timeframe: str | None = None) -> dict[str, Any]:
        return lifecycle.build_context_bundle(project, query, limits, symbol, market, timeframe)
    @app.tool()
    def market_provider_status(provider: str = "TickerSage") -> dict[str, Any]: return market.market_provider_status(provider)
    @app.tool()
    def market_observation_create(provider: str, symbol: str, market_type: str, timeframe: str, observed_at: str | None,
                                  provider_status: str, indicators: list[dict[str, Any]] | None = None, market_context: dict[str, Any] | None = None,
                                  source_reference: dict[str, Any] | None = None, error: dict[str, Any] | None = None, project: str = "TradingResearch",
                                  notes: str | None = None, stale_after: str | None = None, valid_until: str | None = None,
                                  raw_payload_reference: str | None = None, research_session: str | None = None) -> dict[str, Any]:
        return market.market_observation_create(provider=provider, symbol=symbol, market=market_type, timeframe=timeframe, observed_at=observed_at,
            provider_status=provider_status, indicators=indicators, market_context=market_context, source_reference=source_reference, error=error,
            project=project, notes=notes, stale_after=stale_after, valid_until=valid_until, raw_payload_reference=raw_payload_reference, research_session=research_session)
    @app.tool()
    def market_observation_get(observation_id: str) -> dict[str, Any] | None: return market.market_observation_get(observation_id)
    @app.tool()
    def market_research_create(observation_id: str, objective: str, project: str, interpretation: str | None = None, hypothesis: str | None = None,
                               risks: list[str] | None = None, missing_data: list[str] | None = None, status: str = "OBSERVATION") -> dict[str, Any]:
        return market.market_research_create(observation_id=observation_id, objective=objective, project=project, interpretation=interpretation,
            hypothesis=hypothesis, risks=risks, missing_data=missing_data, status=status)
    @app.tool()
    def market_research_get(research_id: str) -> dict[str, Any] | None: return market.market_research_get(research_id)
    @app.tool()
    def trading_hypothesis_create(research_id: str, statement: str, direction: str = "NONE", conditions: list[str] | None = None,
                                  invalidation_conditions: list[str] | None = None, confidence: float = 0.0, evidence: list[str] | None = None) -> dict[str, Any]:
        return market.trading_hypothesis_create(research_id=research_id, statement=statement, direction=direction, conditions=conditions,
            invalidation_conditions=invalidation_conditions, confidence=confidence, evidence=evidence)
    @app.tool()
    def trading_hypothesis_update(hypothesis_id: str, status: str, evidence: list[str] | None = None) -> dict[str, Any]:
        return market.trading_hypothesis_update(hypothesis_id, status, evidence)
    @app.tool()
    def market_candles_fetch(symbol: str, interval: str, limit: int = 100, provider: str = "Binance") -> dict[str, Any]:
        if provider != "Binance": raise ValueError("only configured Binance public provider is supported")
        batch=BinanceMarketDataProvider().get_candles(symbol,interval,limit=limit); store=quant.store; path=store.append_candles(batch); return quant.dataset_manifest_create(batch,path)
    @app.tool()
    def market_dataset_get(dataset_id: str) -> dict[str, Any] | None: return service.get(dataset_id)
    @app.tool()
    def market_dataset_validate(provider: str, market: str, symbol: str, interval: str) -> dict[str, Any]: return quant.store.validate_dataset(provider,market,symbol,interval)
    @app.tool()
    def feature_set_create(dataset_id: str, definitions: list[dict[str, Any]]) -> dict[str, Any]:
        from ai_memory_hub.models.records import FeatureDefinition
        return quant.feature_set_create(dataset_id,[FeatureDefinition(**item) for item in definitions])
    @app.tool()
    def backtest_evidence_create(hypothesis_id: str, dataset_id: str, feature_set_id: str, strategy_name: str, strategy_version: str, parameters: dict[str, Any], results: dict[str, Any], fees: dict[str, Any], slippage_model: dict[str, Any]) -> dict[str, Any]:
        return quant.backtest_evidence_create(hypothesis_id,dataset_id,feature_set_id,strategy_name,strategy_version,parameters,results,fees,slippage_model)
    @app.tool()
    def backtest_evidence_get(evidence_id: str) -> dict[str, Any] | None: return service.get(evidence_id)
    @app.tool()
    def backtest_run_reference(hypothesis_id: str, dataset_id: str, feature_set_id: str, strategy: str, parameters: dict[str, Any], execution_assumptions: dict[str, Any]) -> dict[str, Any]:
        return quant.run_reference(hypothesis_id,dataset_id,feature_set_id,strategy,parameters,execution_assumptions)
    @app.tool()
    def quant_context_build(project: str, query: str, limits: dict[str, int] | None = None, symbol: str | None = None) -> dict[str, Any]:
        return lifecycle.build_context_bundle(project,query,limits,symbol)
    @app.tool()
    def memory_verify_integrity() -> dict[str, Any]:
        return SnapshotManager(service.settings.vault_path).verify_integrity().to_dict()
    @app.tool()
    def memory_latest_handoff(repo: str | None = None) -> dict[str, Any] | None:
        return HandoffManager(service.settings.vault_path).latest(repo_name=repo)
    return app


def main() -> None:
    create_server().run(transport="stdio")

if __name__ == "__main__": main()
