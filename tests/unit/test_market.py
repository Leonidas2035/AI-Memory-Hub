import asyncio
import pytest
from ai_memory_hub.market import ProviderStatus, TickerSageProvider

def test_tickersage_unconfigured_fails_gracefully(monkeypatch):
    monkeypatch.delenv("TICKERSAGE_MCP_URL", raising=False)
    provider=TickerSageProvider()
    assert provider.status == ProviderStatus.NOT_CONFIGURED
    with pytest.raises(RuntimeError, match="not configured"): asyncio.run(provider.get_market_snapshot("BTCUSDT"))
