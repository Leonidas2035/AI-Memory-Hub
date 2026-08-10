# Hermes as a shared-memory client

Hermes is a generic agent client, not a special core-memory type. It can create
sessions with `source_agent: hermes`; Codex analysis can be recorded as bounded
events with `source_agent: codex` provenance where applicable. The same generic
lifecycle supports future Sol and specialized quant agents.

Hermes writes shared durable knowledge such as bounded Codex request/decision
metadata, approved plans, incidents, research summaries and evidence links. It
must not write live account balances, raw positions, raw orders, mark prices or
credentials as durable truth. Those remain references to runtime/exchange state.

Session allocation is collision-safe: a local file lock serializes processes
and a canonical entity record reserves every `SES-YYYYMMDD-NNN` ID across
runtime resets and restarts.
