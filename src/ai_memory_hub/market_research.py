"""Provider-independent market research stored as human-readable Markdown.

The service ingests normalized results supplied by an orchestrator.  It never
calls host MCP tools or invents missing market values.
"""
from __future__ import annotations

import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from ai_memory_hub.lifecycle import redact
from ai_memory_hub.market import ProviderStatus, TickerSageProvider
from ai_memory_hub.models.records import (BacktestEvidence, IndicatorObservation, IndicatorRequest, MarketAnalysisRequest,
    MarketObservation, MarketResearchRecord, MarketSourceReference, TradingHypothesis, ValidationError, now_date)
from ai_memory_hub.service import MemoryService

RESEARCH_STATES = {"OBSERVATION", "HYPOTHESIS", "BACKTESTED", "PAPER_TRADED", "LIVE_VALIDATED", "REJECTED", "DEPRECATED"}
DIRECTIONS = {"LONG", "SHORT", "NEUTRAL", "REGIME", "NONE"}
EVIDENCE_TYPES = {"provider_observation", "historical_data", "backtest", "paper_trade", "live_trade", "external_research", "human_validation"}
FAILURE_STATES = {ProviderStatus.UNAVAILABLE.value, ProviderStatus.TIMEOUT.value, ProviderStatus.NOT_CONFIGURED.value, ProviderStatus.ERROR.value}


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_indicator_requests(indicators: Iterable[dict[str, Any] | IndicatorRequest] | None) -> list[IndicatorRequest]:
    """Merge same indicator/pane periods; EMA main [20,50,200] is one request."""
    merged: dict[tuple[str, str], list[float]] = {}
    for value in indicators or []:
        raw = asdict(value) if isinstance(value, IndicatorRequest) else value
        name, pane = str(raw["name"]).upper(), str(raw.get("pane", "main"))
        if pane not in {"main", "sub"}: raise ValidationError("indicator pane must be main or sub")
        bucket = merged.setdefault((name, pane), [])
        for period in raw.get("parameters", raw.get("params", [])):
            if not isinstance(period, (int, float)) or period <= 0: raise ValidationError("indicator parameters must be positive numbers")
            if period not in bucket: bucket.append(period)
    return [IndicatorRequest(name, tuple(periods), pane) for (name, pane), periods in sorted(merged.items())]


class MarketResearchService:
    def __init__(self, memory: MemoryService):
        self.memory = memory

    def _next_id(self, prefix: str) -> str:
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        root = self.memory.settings.vault_path / "memory" / "research"
        pattern = re.compile(rf"^{prefix}-{day}-(\d+)(?:-|$)", re.I)
        found = [int(match.group(1)) for path in root.rglob("*.md") if (match := pattern.match(path.stem))]
        return f"{prefix}-{day}-" + f"{max(found, default=0)+1:03d}"

    @staticmethod
    def _record_metadata(record_id: str, project: str, source_reference: str, **extra: Any) -> dict[str, Any]:
        return {"id": record_id, "type": "research", "created": now_date(), "updated": now_date(), "source_type": "external_result",
                "source_agent": "codex", "source_reference": source_reference, "author": "codex", "confidence": 0.0,
                "verification_status": "pending", "project": project, "tags": ["market-research"], **extra}

    def market_provider_status(self, provider: str = "TickerSage") -> dict[str, Any]:
        if provider == "TickerSage":
            direct = TickerSageProvider()
            return {"provider": provider, "mode": "direct_provider", "status": direct.status.value,
                    "detail": "No verified local direct transport is configured; external_result ingestion remains available."}
        return {"provider": provider, "mode": "external_result", "status": ProviderStatus.NOT_CONFIGURED.value}

    def market_observation_create(self, *, provider: str, symbol: str, market: str, timeframe: str, observed_at: str | None,
                                  provider_status: str, indicators: list[dict[str, Any]] | None = None,
                                  market_context: dict[str, Any] | None = None, source_reference: dict[str, Any] | None = None,
                                  error: dict[str, Any] | None = None, project: str = "TradingResearch", notes: str | None = None,
                                  stale_after: str | None = None, valid_until: str | None = None, raw_payload_reference: str | None = None,
                                  research_session: str | None = None) -> dict[str, Any]:
        status = provider_status.upper()
        if status not in {item.value for item in ProviderStatus}: raise ValidationError("unknown provider status")
        context, indicator_values = redact(market_context or {}), redact(indicators or [])
        if status in FAILURE_STATES and (context or indicator_values):
            raise ValidationError("failed provider observations cannot contain market context or indicator values")
        if status in FAILURE_STATES and not error:
            raise ValidationError("failed provider observations require an error")
        observation_id = self._next_id("OBS")
        request = redact((source_reference or {}).get("request_parameters", {"symbol": symbol, "market": market, "timeframe": timeframe}))
        source = MarketSourceReference(provider, (source_reference or {}).get("tool"), request,
                                      (source_reference or {}).get("requested_at", utcnow()), status,
                                      (source_reference or {}).get("source_mode", "external_result"))
        metadata = self._record_metadata(observation_id, project, source_reference=research_session or source.tool or provider,
            research_type="market_observation", provider=provider, symbol=symbol, market=market, timeframe=timeframe,
            observation_time=observed_at, provider_status=status, stale_after=stale_after, valid_until=valid_until,
            raw_payload_reference=raw_payload_reference, research_session=research_session, provider_source=(source_reference or {}).get("source"), tags=["market-research", "market-observation", symbol])
        body = "\n\n".join([
            "# Provider\n\n" + f"- Provider: {provider}\n- Tool: {source.tool or 'not supplied'}\n- Mode: {source.source_mode}\n- Source: {(source_reference or {}).get('source', 'not supplied')}\n- Status: {status}\n- Requested at: {source.requested_at}\n- Observation time: {observed_at or 'not supplied'}",
            "# Request\n\n```json\n" + __import__("json").dumps(source.request_parameters, ensure_ascii=False, indent=2) + "\n```",
            "# Market Context\n\n" + ("```json\n" + __import__("json").dumps(context, ensure_ascii=False, indent=2) + "\n```" if context else "No market values supplied."),
            "# Indicators\n\n" + ("```json\n" + __import__("json").dumps(indicator_values, ensure_ascii=False, indent=2) + "\n```" if indicator_values else "No indicator values supplied."),
            "# Provider Errors\n\n" + ("```json\n" + __import__("json").dumps(redact(error), ensure_ascii=False, indent=2) + "\n```" if error else "None recorded."),
            "# Notes\n\n" + (redact(notes) or "None."),
            "# Provenance\n\nExternally supplied provider result. Raw candle history and raw payloads are not stored in Markdown.",
        ])
        path = f"memory/research/market/{now_date()[:4]}/{now_date()[5:7]}/{observation_id.lower()}-{symbol.lower()}.md"
        return self.memory.create(path, metadata, f"{provider} {symbol} {timeframe} observation", body)

    def market_observation_get(self, observation_id: str) -> dict[str, Any] | None:
        item = self.memory.get(observation_id)
        return item if item and item["metadata"].get("research_type") == "market_observation" else None

    def market_research_create(self, *, observation_id: str, objective: str, project: str, interpretation: str | None = None,
                               hypothesis: str | None = None, risks: list[str] | None = None, missing_data: list[str] | None = None,
                               status: str = "OBSERVATION", related_research: list[str] | None = None,
                               projects: list[str] | None = None, strategies: list[str] | None = None, bots: list[str] | None = None) -> dict[str, Any]:
        observation = self.market_observation_get(observation_id)
        if not observation: raise ValidationError("market observation not found")
        if status not in RESEARCH_STATES: raise ValidationError("invalid trading research status")
        research_id = self._next_id("RES")
        meta = observation["metadata"]
        metadata = self._record_metadata(research_id, project, observation_id, research_type="market_analysis", provider=meta["provider"],
            symbol=meta["symbol"], market=meta["market"], timeframe=meta["timeframe"], observation_time=meta.get("observation_time"),
            source_episode=meta.get("research_session"), status=status, validation_status=status, related_observation=observation_id,
            projects=projects or [project], strategies=strategies or [], bots=bots or [], tags=["market-research", meta["symbol"]])
        body = "\n\n".join([
            "# Research Objective\n\n" + redact(objective), "# Provider\n\n- Observation: " + observation_id,
            "# Market Context\n\nSee observation " + observation_id + "; only externally supplied values are evidence.",
            "# Indicators\n\nSee observation " + observation_id + ".", "# Observations\n\nNo additional values calculated by AI-Memory-Hub.",
            "# Interpretation\n\n" + (redact(interpretation) or "None."), "# Hypothesis\n\n" + (redact(hypothesis) or "None."),
            "# Risks\n\n" + "\n".join(f"- {redact(x)}" for x in (risks or ["Not assessed."])),
            "# Missing Data\n\n" + "\n".join(f"- {redact(x)}" for x in (missing_data or ["None recorded."])),
            "# Provider Errors\n\nProvider status is recorded on " + observation_id + ".", "# Evidence\n\n- provider_observation: " + observation_id,
            "# Validation Status\n\n" + status, "# Related Research\n\n" + "\n".join(f"- {x}" for x in (related_research or [])),
            "# Provenance\n\nInterpretation and hypothesis are analyst statements, not raw provider data.",
        ])
        return self.memory.create(f"memory/research/market/{now_date()[:4]}/{now_date()[5:7]}/{research_id.lower()}.md", metadata, objective[:120], body)

    def market_research_get(self, research_id: str) -> dict[str, Any] | None:
        item = self.memory.get(research_id)
        return item if item and item["metadata"].get("research_type") == "market_analysis" else None

    def trading_hypothesis_create(self, *, research_id: str, statement: str, direction: str = "NONE", conditions: list[str] | None = None,
                                  invalidation_conditions: list[str] | None = None, confidence: float = 0.0, evidence: list[str] | None = None) -> dict[str, Any]:
        research = self.market_research_get(research_id)
        if not research: raise ValidationError("market research not found")
        if direction not in DIRECTIONS: raise ValidationError("invalid direction")
        hypothesis_id = self._next_id("HYP")
        meta = research["metadata"]
        metadata = self._record_metadata(hypothesis_id, meta["project"], research_id, research_type="trading_hypothesis", symbol=meta["symbol"], market=meta["market"], timeframe=meta["timeframe"],
            status="HYPOTHESIS", direction=direction, related_research=research_id, evidence=evidence or [research_id], confidence=confidence,
            verification_status="pending", tags=["trading-hypothesis", meta["symbol"]])
        body = "\n\n".join(["# Statement\n\n" + redact(statement), "# Conditions\n\n" + "\n".join(f"- {redact(x)}" for x in (conditions or [])),
            "# Invalidation Conditions\n\n" + "\n".join(f"- {redact(x)}" for x in (invalidation_conditions or [])),
            "# Evidence\n\n" + "\n".join(f"- {x}" for x in (evidence or [research_id])), "# Validation Status\n\nHYPOTHESIS\n\nNot verified trading knowledge."])
        return self.memory.create(f"memory/research/hypotheses/{hypothesis_id.lower()}.md", metadata, statement[:120], body)

    def trading_hypothesis_update(self, hypothesis_id: str, status: str, evidence: list[str] | None = None) -> dict[str, Any]:
        item = self.memory.get(hypothesis_id)
        if not item or item["metadata"].get("research_type") != "trading_hypothesis": raise ValidationError("trading hypothesis not found")
        current = item["metadata"].get("status")
        transitions = {"HYPOTHESIS": {"BACKTESTED", "REJECTED", "DEPRECATED"}, "BACKTESTED": {"PAPER_TRADED", "REJECTED", "DEPRECATED"}, "PAPER_TRADED": {"LIVE_VALIDATED", "REJECTED", "DEPRECATED"}}
        if status not in RESEARCH_STATES or status not in transitions.get(current, set()):
            raise ValidationError("invalid trading validation transition")
        verification = "verified" if status == "LIVE_VALIDATED" and evidence else "pending"
        return self.memory.update(hypothesis_id, metadata={"status": status, "validation_status": status, "evidence": evidence or item["metadata"].get("evidence", []), "verification_status": verification})
