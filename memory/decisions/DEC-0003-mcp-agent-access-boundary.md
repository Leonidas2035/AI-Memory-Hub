---
id: DEC-0003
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
tags: [mcp, security]
---

# MCP is the agent-access boundary

## Context

Multiple providers need one controlled interface.

## Options considered

Direct filesystem access; MCP service.

## Decision

The Memory Service exposes controlled agent operations through MCP.

## Rationale

It centralizes validation and leaves Markdown inspectable.

## Consequences

MCP mutations validate paths, schemas, IDs, YAML, and secret-like content.

## Alternatives

Direct provider-specific storage was rejected.

## Evidence

Repository requirements.
