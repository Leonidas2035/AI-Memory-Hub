import asyncio
from pathlib import Path

import pytest

from ai_memory_hub.config import Settings
from ai_memory_hub.market_research import MarketResearchService, normalize_indicator_requests
from ai_memory_hub.mcp.server import create_server
from ai_memory_hub.models.records import ValidationError
from ai_memory_hub.service import MemoryService


def market(tmp_path: Path):
    memory = MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    return memory, MarketResearchService(memory)


def fixture_observation(service):
    return service.market_observation_create(provider="TickerSage", symbol="BTCUSDT", market="spot", timeframe="1h",
        observed_at="2026-08-10T12:00:00Z", provider_status="AVAILABLE", project="TradingResearch",
        market_context={"close": 100.0}, indicators=[{"name":"EMA", "pane":"main", "params":[20,50,200]}],
        source_reference={"tool":"tickersage.live_kline", "source":"test_fixture", "source_mode":"external_result", "requested_at":"2026-08-10T12:00:01Z"},
        stale_after="2026-08-09", notes="Fixture only; not live data.")


def test_success_timeout_and_no_fabrication_guard(tmp_path):
    memory, service = market(tmp_path); success = fixture_observation(service)
    assert memory.get(success["id"])["metadata"]["provider_status"] == "AVAILABLE"
    assert "tickersage.live_kline" in memory.get(success["id"])["body"]
    timeout = service.market_observation_create(provider="TickerSage", symbol="BTCUSDT", market="spot", timeframe="1h", observed_at=None,
        provider_status="TIMEOUT", error={"type":"mcp_network_error", "message":"Connection timed out"})
    assert "No market values supplied." in memory.get(timeout["id"])["body"]
    with pytest.raises(ValidationError, match="cannot contain"):
        service.market_observation_create(provider="TickerSage", symbol="BTCUSDT", market="spot", timeframe="1h", observed_at=None,
            provider_status="TIMEOUT", market_context={"close": 999}, error={"message":"timeout"})


def test_indicator_normalization_combines_periods(tmp_path):
    result = normalize_indicator_requests([{"name":"EMA","pane":"main","params":[20]}, {"name":"ema","pane":"main","params":[50,200]}])
    assert result[0].name == "EMA" and result[0].parameters == (20, 50, 200)


def test_research_hypothesis_context_staleness_and_e2e_session(tmp_path):
    memory, service = market(tmp_path); observation = fixture_observation(service)
    research = service.market_research_create(observation_id=observation["id"], objective="Analyze BTCUSDT fixture", project="TradingResearch",
        interpretation="Fixture momentum appears elevated.", hypothesis="Fixture continuation may occur.", status="HYPOTHESIS")
    hypothesis = service.trading_hypothesis_create(research_id=research["id"], statement="Fixture continuation may occur.", direction="LONG")
    assert memory.get(hypothesis["id"])["metadata"]["verification_status"] == "pending"
    from ai_memory_hub.lifecycle import LifecycleService
    session = LifecycleService(memory).session_start("TradingResearch", "Analyze BTCUSDT fixture", metadata={"session_type":"market_research"})
    LifecycleService(memory).session_record_event(session["session_id"], "note", {"summary":"Fixture observation recorded", "next_action":"Validate with backtest evidence."})
    done = LifecycleService(memory).session_complete(session["session_id"], force_episode=True)
    bundle = LifecycleService(memory).build_context_bundle("TradingResearch", "BTCUSDT", symbol="BTCUSDT", market="spot", timeframe="1h")
    found = {item["id"]: item for item in bundle["sections"]["MARKET_RESEARCH"]}
    assert done["episode"] and observation["id"] in found
    assert found[observation["id"]]["status"] == "stale"


def test_mcp_market_tools_and_provider_status(tmp_path):
    memory, _ = market(tmp_path); app = create_server(memory)
    status = asyncio.run(app.call_tool("market_provider_status", {}))
    assert status.structured_content["status"] == "NOT_CONFIGURED"
    created = asyncio.run(app.call_tool("market_observation_create", {"provider":"TickerSage","symbol":"BTCUSDT","market_type":"spot","timeframe":"1h","observed_at":None,"provider_status":"TIMEOUT","error":{"message":"timeout"}}))
    assert created.is_error is False


def test_expired_and_unicode_market_observations(tmp_path):
    memory, service = market(tmp_path)
    observation = service.market_observation_create(provider="Fixture", symbol="ETHUSDT", market="spot", timeframe="1h",
        observed_at="2026-08-10T12:00:00Z", provider_status="AVAILABLE", project="TradingResearch", market_context={"label":"Київ fixture"},
        source_reference={"source":"test_fixture"}, valid_until="2000-01-01")
    from ai_memory_hub.lifecycle import LifecycleService
    bundle = LifecycleService(memory).build_context_bundle("TradingResearch", "ETHUSDT", symbol="ETHUSDT")
    assert bundle["sections"]["MARKET_RESEARCH"][0]["status"] == "expired"
    assert "Київ" in memory.get(observation["id"])["body"]
