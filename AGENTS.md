# AI-Memory-Hub agent instructions

Before non-trivial work: determine the active project; read its project state; search accepted decisions and relevant semantic memory; retrieve only recent relevant episodes; and identify unresolved assumptions. Use selective retrieval, not the whole vault.

After significant implementation work: update project state, record an episodic summary with observable results (not chain-of-thought), update or create a decision for architectural choices, and promote only verified durable knowledge into semantic memory.

Rules:

- Markdown tracked by Git is canonical; `.runtime/` indexes and caches are disposable.
- Preserve provenance and distinguish verified facts, decisions, assumptions, hypotheses, and inferences.
- Never store credentials, tokens, or private keys.
- Search before creating durable memory; link, update, or supersede instead of duplicating.
- Never silently overwrite accepted decisions; supersede them.
- Keep short-term context in `.runtime/short-term/`; do not pollute durable memory with transient conversation.
- Use `aimemory validate` after structural memory changes. See `docs/memory-model.md` and `docs/operations.md`.
