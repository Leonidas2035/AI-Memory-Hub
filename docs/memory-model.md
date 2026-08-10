# Memory model

Short-term context is temporary and belongs in `.runtime/short-term/`; it may expire and is not canonical. Episodic notes record observable events. Semantic notes contain durable knowledge and must declare `knowledge_type` as `verified_fact`, `decision`, `assumption`, `hypothesis`, `inference`, or `deprecated_knowledge`. Project-state files describe current reality, not chronological history.

All durable records carry source type, agent, reference, author, timestamps, confidence, and verification status. Use `last_verified`, `valid_until`, and `stale_after` for changeable claims. Contradictions use `conflicts_with`; do not overwrite them silently.

Trading research progresses from observation → hypothesis → backtested → paper_traded → live_validated (or deprecated). A theoretical idea is not profitable proof.
