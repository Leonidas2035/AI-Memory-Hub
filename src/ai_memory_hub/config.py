from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    vault_path: Path
    index_path: Path
    log_level: str = "INFO"
    max_results: int = 10
    max_chars_per_result: int = 1_500
    max_total_context_chars: int = 8_000
    lexical_weight: float = 1.0
    recency_weight: float = 0.10
    project_weight: float = 0.20
    type_weights: dict[str, float] | None = None
    promotion_policy: str = "manual"
    session_significance_threshold: int = 1

    @classmethod
    def from_env(cls, vault_path: str | Path | None = None) -> "Settings":
        vault = Path(vault_path or os.getenv("AI_MEMORY_VAULT_PATH", ".")).resolve()
        configured = os.getenv("AI_MEMORY_INDEX_PATH", ".runtime/index/memory.sqlite3")
        index = Path(configured)
        if not index.is_absolute():
            index = vault / index
        return cls(vault, index, os.getenv("AI_MEMORY_LOG_LEVEL", "INFO"), type_weights={"semantic": .15, "decision": .12, "project-state": .10, "episodic": .05, "task": .05}, promotion_policy=os.getenv("AI_MEMORY_PROMOTION_POLICY", "manual"), session_significance_threshold=int(os.getenv("AI_MEMORY_SESSION_SIGNIFICANCE_THRESHOLD", "1")))
