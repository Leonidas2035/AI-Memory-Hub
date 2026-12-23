from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from ai_memory_hub.config import Settings
from ai_memory_hub.handoff import HandoffManager
from ai_memory_hub.mcp.server import create_server
from ai_memory_hub.models.records import ValidationError
from ai_memory_hub.service import MemoryService


def test_handoff_create_latest_validate_roundtrip_and_mcp(tmp_path: Path):
    vault = tmp_path / "vault"
    hm = HandoffManager(vault)
    created = hm.create(
        owner="codex",
        repo_name="AI-Memory-Hub",
        active_branch="feat/m3-dream-snapshots-handoff",
        head_sha="9653c74",
        next_slice="Phase M4 retrieval ranking",
        passing_tests=["pytest -q tests (57 passed)"],
        open_blockers=["None"],
        do_not_touch=["/home/layman/Hermes-GPT"],
        citations=["src/ai_memory_hub/snapshots.py:1", "9653c74"],
    )
    assert (vault / created["json_path"]).is_file()
    assert (vault / created["markdown_path"]).is_file()

    latest = hm.latest(repo_name="AI-Memory-Hub")
    assert latest is not None
    assert latest["handoff_id"] == created["handoff_id"]

    check = hm.validate(created["handoff_id"])
    assert check["valid"] is True

    # Read-only MCP tool returns latest handoff.
    service = MemoryService(Settings(vault, vault / ".runtime/index/db.sqlite3"))
    app = create_server(service)
    mcp_res = asyncio.run(app.call_tool("memory_latest_handoff", {"repo": "AI-Memory-Hub"}))
    payload = mcp_res.structured_content.get("result", mcp_res.structured_content)
    assert payload["handoff_id"] == created["handoff_id"]

    # CLI validate works on ID and JSON path.
    cli_res = subprocess.run(
        [sys.executable, "-m", "ai_memory_hub.cli", "--vault", str(vault), "handoff", "validate", created["handoff_id"], "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli_res.returncode == 0
    assert json.loads(cli_res.stdout)["valid"] is True


def test_handoff_fails_closed_on_missing_fields_missing_citation_and_secrets(tmp_path: Path):
    vault = tmp_path / "vault"
    hm = HandoffManager(vault)

    # Missing required field.
    with pytest.raises(ValidationError, match="next_slice"):
        hm.create(
            owner="codex",
            repo_name="AI-Memory-Hub",
            active_branch="main",
            head_sha="9653c74",
            next_slice="",
            citations=["src/ai_memory_hub/cli.py:1"],
        )

    # Missing concrete citation.
    with pytest.raises(ValidationError, match="citation"):
        hm.create(
            owner="codex",
            repo_name="AI-Memory-Hub",
            active_branch="main",
            head_sha="9653c74",
            next_slice="Next step",
            citations=["just a vague note"],
        )

    # Secret injection rejected without leaking raw secret.
    secret = "ghp_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
    with pytest.raises(ValidationError) as exc_info:
        hm.create(
            owner="codex",
            repo_name="AI-Memory-Hub",
            active_branch="main",
            head_sha="9653c74",
            next_slice=f"Use token {secret}",
            citations=["src/ai_memory_hub/cli.py:1"],
        )
    assert "AbCdEfGhIjKlMnOpQrStUvWxYz" not in str(exc_info.value)
