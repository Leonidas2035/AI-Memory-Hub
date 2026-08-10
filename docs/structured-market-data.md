# Structured market data and evidence

Binance public spot klines provide normalized OHLCV without credentials. Candles are validated and stored only in ignored `data/market/` Parquet files. Markdown contains compact dataset manifests, feature definitions/version hashes, and backtest evidence—not raw rows.

Features are deterministic local calculations with explicit versions and warmups. The reference EMA-crossover backtest exists solely to exercise evidence flow; fees and fixed-bps slippage are required assumptions. It does not imply profitability. Feature values at time T are computed from candles through T only; this is a basic safeguard, not a complete research-bias framework.
