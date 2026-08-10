#!/usr/bin/env python3
"""Idempotently prepare and validate a local vault."""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ai_memory_hub.config import Settings
from ai_memory_hub.service import MemoryService

def main() -> None:
    if sys.version_info < (3, 11): raise SystemExit("Python 3.11+ is required")
    vault = Path(__file__).resolve().parents[1]
    for directory in (".runtime/short-term", ".runtime/cache", ".runtime/index", "memory/semantic", "memory/episodic", "memory/project-state", "memory/decisions", "memory/tasks", "memory/research", "memory/entities", "inbox/chatgpt", "inbox/codex", "inbox/human", "inbox/external", "archive/conversations"):
        (vault / directory).mkdir(parents=True, exist_ok=True)
    probe = vault / ".runtime" / ".write-probe"; probe.write_text("ok", encoding="utf-8"); probe.unlink()
    service = MemoryService(Settings.from_env(vault))
    errors=[]
    for file in service.store.iter_markdown_files():
        try: service.store.parse(file.relative_to(vault))
        except Exception as exc: errors.append(f"{file}: {exc}")
    if errors: raise SystemExit("Vault validation failed:\n" + "\n".join(errors))
    print(service.reindex())
    print(service.health())
if __name__ == "__main__": main()
