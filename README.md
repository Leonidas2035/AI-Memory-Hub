## Session lifecycle

AI-Memory-Hub is a local, Markdown-first shared memory layer for humans and AI agents. The repository root is an Obsidian vault; Git-versioned Markdown is canonical, while SQLite search indexes under `.runtime/` are disposable derived state.

## Architecture

`Obsidian / agents → MCP Memory API → Memory Service → Markdown vault + SQLite index → Git`

The four actual storage boundaries are `.runtime/short-term/` (temporary, ignored), `memory/episodic/` (what happened), `memory/semantic/` (durable classified knowledge), and `memory/project-state/` (current reality).

## Quick start

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev,mcp]'
python scripts/bootstrap.py
aimemory health
aimemory validate
aimemory index rebuild
aimemory search MCP
python -m pytest
```

On Windows, activate with `.venv\\Scripts\\activate`.

## Obsidian

Open this repository folder as a vault and begin at [[HOME]]. No community plugin is required. Volatile workspace state is ignored; portable Markdown, YAML properties, tags, and wikilinks are retained.

## Codex and MCP

Copy `.codex/config.toml.example` to `.codex/config.toml` after installing the optional `mcp` extra. Alternatively add a project server with Codex’s `codex mcp add` workflow, pointing to `ai-memory-hub-mcp`. Verify with `codex mcp list` and `/mcp`. The initial server is STDIO-only and exposes `memory_health`, `memory_search`, `memory_get`, creation/update operations, project operations, tasks, validation, and reindexing.

## Search, tasks, and projects

`aimemory search "MCP" --project AI-Memory-Hub` uses SQLite FTS5 and metadata filters. Task records live in `memory/tasks/` and are structured frontmatter, not checkbox-only notes. Project state summarizes reality rather than chronology.

## TickerSage and ChatGPT status

TickerSage is an optional adapter and is **not configured** without a verified endpoint in `TICKERSAGE_MCP_URL`; no endpoint is guessed. ChatGPT local filesystem access is not assumed. The local MVP supports Codex plus Obsidian; a secured remote Streamable HTTP MCP design is documented, but not deployed.

## Security and limitations

See [SECURITY.md](SECURITY.md). Do not commit credentials. MCP SDK installation and remote integrations are external prerequisites. MVP search is lexical; vector interfaces are present but embeddings are optional.

## Documentation

See [ARCHITECTURE.md](ARCHITECTURE.md), `docs/`, [AGENTS.md](AGENTS.md), and [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md).
# AI-Memory-Hub

AI-Memory-Hub is a Markdown-first, Obsidian-compatible memory vault with a rebuildable SQLite FTS index and local MCP server.

For substantial Codex work, use `aimemory session start PROJECT "objective"`, record concise observable events, and use `aimemory session complete SESSION_ID`. Completion creates a durable episode when significant, updates a compact project snapshot, and creates pending promotion candidates. Build a focused future-work briefing with `aimemory context build PROJECT "query"`.

See [session memory](docs/session-memory.md), [promotion](docs/promotion.md), and [context retrieval](docs/context-retrieval.md).

Market research accepts externally normalized provider results; it does not make local live-provider calls. See [market data](docs/market-data.md), [TickerSage](docs/tickersage.md), and [trading research lifecycle](docs/trading-research-lifecycle.md).

Structured Binance public data is validated and stored as ignored Parquet; Markdown retains only reproducible dataset, feature, and evidence metadata. See [structured market data](docs/structured-market-data.md).

The built-in EMA crossover runner is a deterministic reference/test strategy with next-bar execution, not production trading logic. See [backtesting](docs/backtesting.md) and [quant context](docs/quant-context.md).
