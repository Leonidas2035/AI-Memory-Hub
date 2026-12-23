from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from ai_memory_hub.dream import DreamEngine
from ai_memory_hub.inbox_gateway import (
    FasterWhisperLocalTranscriber,
    OptionalDependencyMissing,
    StrictInboxDispatcher,
)
from ai_memory_hub.models.records import ValidationError


def test_allowlist_and_group_chat_rejected_fail_closed(tmp_path: Path):
    with pytest.raises(ValidationError):
        StrictInboxDispatcher(tmp_path, frozenset())

    dispatcher = StrictInboxDispatcher(tmp_path, frozenset({101, 202}))
    unauth = dispatcher.ingest(user_id=999, text="/status")
    assert unauth.accepted is False
    assert unauth.action == "rejected_unauthorized_user"

    group = dispatcher.ingest(user_id=101, text="/status", chat_type="group", chat_id=-100123)
    assert group.accepted is False
    assert group.action == "rejected_disallowed_chat"

    channel = dispatcher.ingest(user_id=101, text="/status", chat_type="channel")
    assert channel.accepted is False
    assert channel.action == "rejected_disallowed_chat"


def test_command_whitelist_and_arbitrary_text_rejection(tmp_path: Path):
    dispatcher = StrictInboxDispatcher(tmp_path, frozenset({42}))
    for cmd in ("/status", "/audit_summary", "/proposals", "/pause_alerts"):
        res = dispatcher.ingest(user_id=42, text=cmd)
        assert res.accepted is True
        assert res.command == cmd

    bad_cmd = dispatcher.ingest(user_id=42, text="/rm_all")
    assert bad_cmd.accepted is False
    assert bad_cmd.action == "rejected_unknown_command"

    arbitrary = dispatcher.ingest(user_id=42, text="run shell command ls -la")
    assert arbitrary.accepted is False
    assert arbitrary.action == "rejected_non_command"


def test_quarantine_sanitizes_secrets_unicode_and_dream_skips_it(tmp_path: Path):
    vault = tmp_path / "vault"
    dispatcher = StrictInboxDispatcher(vault, frozenset({42}))
    secret = "sk-ant-api03-QuarantineSecretTokenValue12345678"
    for _ in range(3):
        res = dispatcher.ingest(
            user_id=42,
            text=f"Forwarded\u200b\u202e message with {secret}",
            forwarded=True,
            source_kind="forward",
        )
        assert res.accepted is True
        assert res.quarantined is True
        assert res.privacy_redactions >= 2
        q_file = vault / res.quarantine_path
        content = q_file.read_text(encoding="utf-8")
        assert "trust_level: untrusted" in content
        assert "QuarantineSecretTokenValue" not in content
        assert "\u200b" not in content
        assert "\u202e" not in content

    listed = dispatcher.list_quarantine()
    assert len(listed) >= 1
    assert all(item["trust_level"] == "untrusted" for item in listed)

    # DreamEngine MUST ignore everything in inbox/quarantine/.
    dream_report = DreamEngine(vault).run(min_evidence=1)
    assert dream_report["proposed_candidates"] == []


def test_cli_inbox_ingest_and_list_quarantine(tmp_path: Path):
    vault = tmp_path / "vault"
    res = subprocess.run(
        [
            sys.executable,
            "-m",
            "ai_memory_hub.cli",
            "--vault",
            str(vault),
            "inbox",
            "ingest",
            "--user-id",
            "77",
            "--allowed-user-id",
            "77",
            "--text",
            "https://example.com/article",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    assert payload["quarantined"] is True

    listing = subprocess.run(
        [sys.executable, "-m", "ai_memory_hub.cli", "--vault", str(vault), "inbox", "list-quarantine", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert listing.returncode == 0
    assert len(json.loads(listing.stdout)) == 1


def test_lazy_transcriber_fails_cleanly_without_faster_whisper(tmp_path: Path):
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"fake-audio")
    transcriber = FasterWhisperLocalTranscriber(device="cpu", compute_type="int8")
    with pytest.raises(OptionalDependencyMissing, match="faster-whisper"):
        transcriber.transcribe(audio)
