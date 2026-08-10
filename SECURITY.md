# Security

The repository is intended to be private. Never commit credentials, bearer tokens, exchange keys, OAuth material, or `.env` files. The service rejects writes outside approved memory directories and performs a conservative secret-pattern check before writes.

The local MCP server is STDIO-only in the MVP. Do not expose it on a network. A future HTTP deployment requires TLS, authentication, explicit allow-lists, rate limiting, and audit logging as documented in `docs/chatgpt-integration.md`.

SQLite indexes under `.runtime/` are derived and ignored by Git. Review Git diffs before commits.
