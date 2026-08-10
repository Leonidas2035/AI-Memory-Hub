# Reference backtesting

`reference_ema_cross_v1` is a deterministic test strategy, not an execution engine or profitability claim. A crossover is observed at candle close T and executed at next-bar open T+1. It supports FLAT/LONG only, explicit initial capital, fee bps, and fixed slippage bps; an unclosed final position is not fabricated into a completed trade.
