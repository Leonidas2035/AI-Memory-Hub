---
id: DEC-0004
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
tags: [codex, architecture]
---

# Codex local memories are auxiliary, not canonical

## Context

Codex may retain local recall information.

## Options considered

Treat internal memory as canonical; use the vault as canonical.

## Decision

Codex local memory is an auxiliary cache only.

## Rationale

The vault remains portable, inspectable, and shared.

## Consequences

Internal Codex memory files are not copied or manipulated.

## Alternatives

Provider-owned state as source of truth was rejected.

## Evidence

Repository requirements.
