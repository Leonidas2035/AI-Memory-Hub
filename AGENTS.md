# AI-Memory-Hub agent instructions

Before non-trivial work: determine the active project; read its project state; search accepted decisions and relevant semantic memory; retrieve only recent relevant episodes; and identify unresolved assumptions. Use selective retrieval, not the whole vault. Start a Codex work session for significant work.

After significant implementation work: update project state, record an episodic summary with observable results (not chain-of-thought), update or create a decision for architectural choices, and promote only verified durable knowledge into semantic memory.

Rules:

- Markdown tracked by Git is canonical; `.runtime/` indexes and caches are disposable.
- Preserve provenance and distinguish verified facts, decisions, assumptions, hypotheses, and inferences.
- Never store credentials, tokens, or private keys.
- Search before creating durable memory; link, update, or supersede instead of duplicating.
- Never silently overwrite accepted decisions; supersede them.
- Keep short-term context in `.runtime/short-term/`; do not pollute durable memory with transient conversation.
- Use `aimemory validate` after structural memory changes. See `docs/memory-model.md` and `docs/operations.md`.
- During a significant session, record only material observable events (files, concise commands/tests, decisions, errors, blockers, tasks, commits, and pushes). Never record private reasoning or full command output.
- After validated significant work, complete the session. This creates an episode, applies a compact verified project-state delta, and may create promotion candidates. Review candidates before promoting; uncertainty remains an assumption or hypothesis.
- For significant market research, retrieve relevant state, accepted decisions, validated knowledge, and recent symbol/timeframe research; start a `market_research` session. Record provider status, keep observation, interpretation, and hypothesis separate, and never auto-promote an indicator observation to trading knowledge.
- Before accepting backtest evidence, verify its structured dataset, feature version, fees, slippage, and obvious look-ahead boundary. Never infer profit from a chart or unscoped backtest result.
