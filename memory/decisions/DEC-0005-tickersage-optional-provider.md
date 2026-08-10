---
id: DEC-0005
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
tags: [tickersage, market-data]
---

# TickerSage is an optional market provider

## Context

Market integrations must not control durable memory availability.

## Options considered

Hard dependency; provider adapter.

## Decision

TickerSage is one optional MarketDataProvider implementation.

## Rationale

The core system works without credentials or a remote endpoint.

## Consequences

Unavailable configuration is explicit and tested.

## Alternatives

Fabricating an endpoint is prohibited.

## Evidence

Repository requirements.
