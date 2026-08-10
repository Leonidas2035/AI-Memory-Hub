# TickerSage

TickerSage is behind `MarketDataProvider`. As no verified endpoint or authentication method is present, `TickerSageProvider` reports `not_configured` and fails explicitly instead of generating data. To enable it, provide a verified endpoint in `TICKERSAGE_MCP_URL`, an authentication mechanism if required, and provider contract details; then implement the authenticated transport and contract test. No live integration is claimed.
