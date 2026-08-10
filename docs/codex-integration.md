# Codex integration

Install the optional MCP dependency and copy `.codex/config.toml.example` to a project-local `.codex/config.toml`. Do not edit global configuration automatically.

Alternatively use `codex mcp add` with the `ai-memory-hub-mcp` command and set `AI_MEMORY_VAULT_PATH` to this vault. Verify with `codex mcp list` and `/mcp`. Before significant work follow the retrieval workflow in `AGENTS.md`; after it, record observable outcomes in project state and an episode.
