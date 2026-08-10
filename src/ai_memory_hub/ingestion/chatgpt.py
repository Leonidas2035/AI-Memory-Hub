from __future__ import annotations

from ai_memory_hub.storage.markdown import MarkdownStore

def parse_import(store: MarkdownStore, path: str) -> dict:
    """Read a manually imported ChatGPT note as unverified candidate input only."""
    record = store.parse(path)
    if not path.startswith("inbox/chatgpt/"):
        raise ValueError("ChatGPT imports must reside in inbox/chatgpt")
    return {"source": record.metadata, "raw_body": record.body, "candidates": {"episode": True, "tasks": [], "semantic": [], "decisions": [], "open_questions": []}, "automatic_promotion": False}
