# Market data boundary

AI-Memory-Hub stores small observation summaries, values actually supplied by a provider, interpretation, hypotheses, and provenance. It does not store candle histories or raw provider payloads in Markdown. Provider states are `AVAILABLE`, `UNAVAILABLE`, `TIMEOUT`, `NOT_CONFIGURED`, `ERROR`, and `PARTIAL`.

On failure, an observation may record the request, status, timestamp, and error only. Context or indicator values are rejected, preventing fabricated market data. Provider-specific fields stay in `source_reference`; the core remains provider-independent.
