# Trading research lifecycle

`MarketObservation → MarketResearchRecord → TradingHypothesis → Backtest → Paper trading → Live validation` is explicit. Observations are evidence, interpretations are analyst statements, and hypotheses are unverified. A provider signal alone never creates semantic trading knowledge.

Market research is highly perishable: records use `observed_at`, `stale_after`, and `valid_until`; context labels them fresh, stale, expired, conflicting, or unverified. A market-research session reuses the normal Codex session lifecycle rather than creating a parallel engine.
