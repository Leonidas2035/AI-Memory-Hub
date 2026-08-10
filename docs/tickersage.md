# TickerSage

TickerSage is optional. AI-Memory-Hub uses `external_result` mode: Codex calls the host tool and submits a normalized result. No local service invokes `tickersage.live_kline` directly. `direct_provider` remains an unconfigured future adapter mode.

Verified host metadata exposes `tickersage.live_kline`, described as rendering a Binance crypto or stock chart, with selectable intervals and indicators. It does not document a structured OHLCV or indicator-value response contract. The 2026-08-10 live request for BTCUSDT spot 1h (combined EMA 20/50/200, RSI, MACD, VOL) timed out at `https://tickersage.toolpipe.ai/mcp`; status is recorded as `TIMEOUT`, not market data.

Therefore TickerSage is visual/analytical context only until structured output is verified. Bulk candles and deterministic quantitative calculations belong in a future structured provider such as Binance, MarketDataHub, Parquet, or a time-series database. Provider headers, tokens, and raw payloads are never stored.
