from __future__ import annotations

import os
from enum import Enum
from typing import Any, Protocol


class ProviderStatus(str, Enum):
    AVAILABLE = "available"
    NOT_CONFIGURED = "not_configured"
    UNREACHABLE = "unreachable"
    UNSUPPORTED = "unsupported"

class MarketDataProvider(Protocol):
    async def get_candles(self, symbol: str, timeframe: str, **kwargs: Any) -> list[dict[str, Any]]: ...
    async def get_indicators(self, symbol: str, timeframe: str, **kwargs: Any) -> dict[str, Any]: ...
    async def get_market_snapshot(self, symbol: str, **kwargs: Any) -> dict[str, Any]: ...

class TickerSageProvider:
    """Adapter placeholder; no endpoint is guessed or fabricated."""
    def __init__(self, endpoint: str | None = None, token: str | None = None):
        self.endpoint = endpoint or os.getenv("TICKERSAGE_MCP_URL")
        self.token = token or os.getenv("TICKERSAGE_TOKEN")
    @property
    def status(self) -> ProviderStatus:
        return ProviderStatus.AVAILABLE if self.endpoint else ProviderStatus.NOT_CONFIGURED
    async def _unavailable(self) -> None:
        raise RuntimeError("TickerSage is not configured: set a verified TICKERSAGE_MCP_URL; no endpoint is assumed")
    async def get_candles(self, symbol: str, timeframe: str, **kwargs: Any) -> list[dict[str, Any]]: await self._unavailable(); return []
    async def get_indicators(self, symbol: str, timeframe: str, **kwargs: Any) -> dict[str, Any]: await self._unavailable(); return {}
    async def get_market_snapshot(self, symbol: str, **kwargs: Any) -> dict[str, Any]: await self._unavailable(); return {}
