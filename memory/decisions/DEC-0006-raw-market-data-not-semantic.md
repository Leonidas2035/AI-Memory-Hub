---
id: DEC-0006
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
tags: [market-data, semantic]
---

# Raw market time series are not semantic memory

## Context

Market candles are high-volume observations, not durable conclusions.

## Options considered

Commit raw series; retain conclusions and provenance.

## Decision

Keep raw time series in market-data systems and store only references, research, and validated conclusions in the vault.

## Rationale

This prevents Git and semantic memory from being flooded.

## Consequences

Research must preserve provider and observation provenance.

## Alternatives

Storing every candle in Markdown was rejected.

## Evidence

Repository requirements.
