# Promotion

Episodes are evidence of work performed. Semantic memory is durable reusable knowledge and is never a wholesale copy of an episode. Completion extracts concise decision/note candidates with their episode evidence.

The default policy is `manual`: a candidate needs explicit approval. `safe_auto` is reserved for clearly verified project facts; `disabled` produces no candidates. A hypothesis is never promoted as a verified fact, and model-authored text is not evidence by itself. Trading claims retain their `hypothesis`, `backtested`, `paper_traded`, or `live_validated` status when that future domain is enabled.

Review compares same-project semantic records with normalized-token Jaccard similarity. At ≥0.72 a candidate is rejected as a duplicate; related candidates at ≥0.45 are surfaced for linking/conflict handling. Conflict records are never overwritten or resolved automatically.
