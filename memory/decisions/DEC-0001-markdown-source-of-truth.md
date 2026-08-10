---
id: DEC-0001
type: decision
status: accepted
created: '2026-08-10'
updated: '2026-08-10'
project: AI-Memory-Hub
source_type: human
source_agent: human
source_reference: repository-requirements
author: human
confidence: 1.0
verification_status: accepted
tags: [architecture, markdown]
---

# Markdown is canonical durable memory

## Context

Agents require durable, inspectable shared context.

## Options considered

Markdown with Git; database-only storage; opaque vector storage.

## Decision

Markdown notes tracked by Git are the canonical durable knowledge store.

## Rationale

They remain human-editable in Obsidian and can be audited and rebuilt.

## Consequences

Indexes and vectors are derived state and must be rebuildable.

## Alternatives

Database-only storage was rejected for canonical knowledge.

## Evidence

Repository requirements.
