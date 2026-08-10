# Context retrieval

`build_context_bundle` returns selected `PROJECT_STATE`, `DECISIONS`, `SEMANTIC_MEMORY`, `RECENT_EPISODES`, `ACTIVE_TASKS`, and `KNOWN_BLOCKERS` sections. It does not concatenate the vault.

Authority order is: accepted decision, verified semantic memory, current project state, verified recent episode, active task, assumption, hypothesis. Lexical relevance is primary (1.0); recency (0.10) and project match (0.20) are supplemental. An accepted decision therefore remains authoritative even when a newer lower-authority record exists.

Defaults are 8,000 total characters, 16 records, five semantic records/decisions, three episodes, and four tasks. Every returned item is labeled `fresh`, `stale`, `expired`, `conflicting`, or `unverified` from its metadata; relevant stale information is shown rather than silently omitted.
