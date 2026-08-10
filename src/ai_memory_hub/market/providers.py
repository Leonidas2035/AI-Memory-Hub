from __future__ import annotations

import os
from enum import Enum
from typing import Any, Protocol


class ProviderStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    TIMEOUT = "TIMEOUT"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    ERROR = "ERROR"
    PARTIAL = "PARTIAL"

class MarketDataProvider(Protocol):
    async def market_snapshot(self, symbol: str, market: str, timeframe: str, **kwargs: Any) -> dict[str, Any]: ...
    async def technical_context(self, symbol: str, market: str, timeframe: str, **kwargs: Any) -> dict[str, Any]: ...
    async def health(self) -> ProviderStatus: ...

class TickerSageProvider:
    """Adapter placeholder; no endpoint is guessed or fabricated."""
    def __init__(self, endpoint: str | None = None, token: str | None = None):
        self.endpoint = endpoint or os.getenv("TICKERSAGE_MCP_URL")
        self.token = token or os.getenv("TICKERSAGE_TOKEN")
    @property
    def status(self) -> ProviderStatus:
        return ProviderStatus.AVAILABLE if self.endpoint else ProviderStatus.NOT_CONFIGURED
    async def health(self) -> ProviderStatus: return self.status
    async def _unavailable(self) -> None:
        raise RuntimeError("TickerSage is not configured: set a verified TICKERSAGE_MCP_URL; no endpoint is assumed")
    async def market_snapshot(self, symbol: str, market: str, timeframe: str, **kwargs: Any) -> dict[str, Any]: await self._unavailable(); return {}
    async def technical_context(self, symbol: str, market: str, timeframe: str, **kwargs: Any) -> dict[str, Any]: await self._unavailable(); return {}
    # Legacy aliases remain available to callers from the initial architecture.
    async def get_candles(self, symbol: str, timeframe: str, **kwargs: Any) -> list[dict[str, Any]]: await self._unavailable(); return []
    async def get_indicators(self, symbol: str, timeframe: str, **kwargs: Any) -> dict[str, Any]: await self._unavailable(); return {}
    async def get_market_snapshot(self, symbol: str, **kwargs: Any) -> dict[str, Any]: await self._unavailable(); return {}
