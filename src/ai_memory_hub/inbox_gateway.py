"""Phase M4: Zero-trust quarantine inbox and strict command dispatcher.

All external intake (forwarded messages, links, file attachments, voice
transcripts) passes through PrivacyBoundary and lands in ``inbox/quarantine/``
with ``trust_level: untrusted`` so DreamEngine and active rules ignore it.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Protocol

import yaml

from ai_memory_hub.models.records import ValidationError
from ai_memory_hub.privacy_boundary import DEFAULT_PRIVACY_BOUNDARY, PrivacyBoundary

QUARANTINE_REL = "inbox/quarantine"
ALLOWED_COMMANDS = frozenset({"/status", "/audit_summary", "/note", "/proposals", "/pause_alerts"})
SourceKind = Literal["text", "voice", "forward", "file"]
_ALLOWED_CHAT_TYPES = frozenset({"private", "dm", ""})
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_COMMAND_RE = re.compile(r"^(/[a-z_]+)(?:@[A-Za-z0-9_]+)?(?:\s+(.*))?$", re.DOTALL | re.IGNORECASE)


class OptionalDependencyMissing(RuntimeError):
    """Raised when an optional offline adapter dependency is not installed."""


class TranscriberProtocol(Protocol):
    def transcribe(self, audio_path: Path) -> str: ...


class FasterWhisperLocalTranscriber:
    """Offline-only lazy adapter for faster-whisper (default CPU int8)."""

    def __init__(
        self,
        *,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        local_files_only: bool = True,
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.local_files_only = local_files_only
        self._model: Any = None

    def _load_model(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except ImportError as exc:
            raise OptionalDependencyMissing(
                "optional dependency 'faster-whisper' is not installed; "
                "offline local transcription requires `pip install faster-whisper`"
            ) from exc
        self._model = WhisperModel(
            self.model_size,
            device=self.device,
            compute_type=self.compute_type,
            local_files_only=self.local_files_only,
        )
        return self._model

    def transcribe(self, audio_path: Path) -> str:
        if not audio_path.is_file():
            raise ValidationError(f"audio file not found: {audio_path}")
        model = self._load_model()
        segments, _ = model.transcribe(str(audio_path))
        return " ".join(str(seg.text).strip() for seg in segments if str(seg.text).strip())


@dataclass(frozen=True)
class DispatchResult:
    accepted: bool
    action: str
    command: str | None
    quarantined: bool
    quarantine_path: str | None
    privacy_redactions: int
    violation_rules: tuple[str, ...]
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "action": self.action,
            "command": self.command,
            "quarantined": self.quarantined,
            "quarantine_path": self.quarantine_path,
            "privacy_redactions": self.privacy_redactions,
            "violation_rules": list(self.violation_rules),
            "message": self.message,
        }


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _atomic_write_text(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".quar-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


class StrictInboxDispatcher:
    """Zero-trust dispatcher enforcing allowlist, command whitelist, and quarantine."""

    def __init__(
        self,
        vault: Path,
        allowed_user_ids: frozenset[int],
        *,
        boundary: PrivacyBoundary | None = None,
    ) -> None:
        if not allowed_user_ids or not all(isinstance(uid, int) and not isinstance(uid, bool) for uid in allowed_user_ids):
            raise ValidationError("allowed_user_ids must be a non-empty frozenset of exact integers")
        self.vault = vault.resolve()
        self.allowed_user_ids = allowed_user_ids
        self.boundary = boundary or DEFAULT_PRIVACY_BOUNDARY
        self.quarantine_dir = self.vault / QUARANTINE_REL

    def _write_quarantine(
        self,
        *,
        user_id: int,
        source_kind: str,
        raw_text: str,
        command: str | None = None,
    ) -> tuple[str, int, tuple[str, ...]]:
        report = self.boundary.check(raw_text, location=f"{QUARANTINE_REL}/intake")
        sanitized = report.sanitized_text
        digest = hashlib.sha256(sanitized.encode("utf-8")).hexdigest()
        received_at = _utcnow_iso()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        short_hash = digest[:10]
        target = self.quarantine_dir / f"q-{stamp}-{short_hash}.md"
        counter = 1
        while target.exists():
            counter += 1
            target = self.quarantine_dir / f"q-{stamp}-{short_hash}-{counter}.md"

        meta: dict[str, Any] = {
            "id": f"Q-{stamp}-{short_hash}",
            "trust_level": "untrusted",
            "source_kind": source_kind,
            "received_at": received_at,
            "sha256": digest,
            "privacy_redactions": report.redaction_count,
            "sender_user_id": user_id,
            "violation_rules": [v.rule_id for v in report.violations],
        }
        if command:
            meta["command"] = command
        header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
        content = f"---\n{header}\n---\n\n# Quarantined Intake ({source_kind})\n\n{sanitized.rstrip()}\n"
        _atomic_write_text(target, content)
        return (
            target.relative_to(self.vault).as_posix(),
            report.redaction_count,
            tuple(v.rule_id for v in report.violations),
        )

    def ingest(
        self,
        *,
        user_id: int,
        text: str,
        chat_type: str = "private",
        chat_id: int | None = None,
        forwarded: bool = False,
        source_kind: SourceKind = "text",
    ) -> DispatchResult:
        # 1. Exact integer allowlist check (fail-closed).
        if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id not in self.allowed_user_ids:
            return DispatchResult(
                accepted=False,
                action="rejected_unauthorized_user",
                command=None,
                quarantined=False,
                quarantine_path=None,
                privacy_redactions=0,
                violation_rules=(),
                message="user_id is not in allowed_user_ids",
            )

        # 2. Reject group/channel chats fail-closed.
        normalized_chat = str(chat_type or "").strip().casefold()
        if normalized_chat not in _ALLOWED_CHAT_TYPES or (chat_id is not None and chat_id < 0):
            return DispatchResult(
                accepted=False,
                action="rejected_disallowed_chat",
                command=None,
                quarantined=False,
                quarantine_path=None,
                privacy_redactions=0,
                violation_rules=(),
                message="group and channel chats are rejected",
            )

        effective_kind = "forward" if forwarded else source_kind
        has_link = bool(_URL_RE.search(text or ""))

        # 3. Any forwarded message, link, file attachment, or voice transcript -> quarantine.
        if forwarded or effective_kind in {"forward", "file", "voice"} or has_link:
            q_path, redactions, rules = self._write_quarantine(
                user_id=user_id,
                source_kind=effective_kind,
                raw_text=text or "",
            )
            return DispatchResult(
                accepted=True,
                action="quarantined",
                command=None,
                quarantined=True,
                quarantine_path=q_path,
                privacy_redactions=redactions,
                violation_rules=rules,
                message=f"intake quarantined as untrusted ({effective_kind})",
            )

        # 4. Fixed command whitelist ONLY for direct text messages.
        match = _COMMAND_RE.match((text or "").strip())
        if not match:
            return DispatchResult(
                accepted=False,
                action="rejected_non_command",
                command=None,
                quarantined=False,
                quarantine_path=None,
                privacy_redactions=0,
                violation_rules=(),
                message="arbitrary text execution is rejected; use an allowlisted command",
            )

        cmd = match.group(1).casefold()
        arg_text = (match.group(2) or "").strip()
        if cmd not in ALLOWED_COMMANDS:
            return DispatchResult(
                accepted=False,
                action="rejected_unknown_command",
                command=cmd,
                quarantined=False,
                quarantine_path=None,
                privacy_redactions=0,
                violation_rules=(),
                message=f"command {cmd} is not in ALLOWED_COMMANDS",
            )

        if cmd == "/note":
            q_path, redactions, rules = self._write_quarantine(
                user_id=user_id,
                source_kind="text",
                raw_text=arg_text,
                command="/note",
            )
            return DispatchResult(
                accepted=True,
                action="note_quarantined",
                command="/note",
                quarantined=True,
                quarantine_path=q_path,
                privacy_redactions=redactions,
                violation_rules=rules,
                message="note stored in untrusted quarantine pending review",
            )

        return DispatchResult(
            accepted=True,
            action="command_accepted",
            command=cmd,
            quarantined=False,
            quarantine_path=None,
            privacy_redactions=0,
            violation_rules=(),
            message=f"command {cmd} accepted",
        )

    def list_quarantine(self) -> list[dict[str, Any]]:
        if not self.quarantine_dir.exists():
            return []
        items: list[dict[str, Any]] = []
        for path in sorted(self.quarantine_dir.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            meta: dict[str, Any] = {}
            if raw.startswith("---\n"):
                parts = raw.split("---\n", 2)
                if len(parts) == 3:
                    loaded = yaml.safe_load(parts[1]) or {}
                    if isinstance(loaded, dict):
                        meta = loaded
            items.append(
                {
                    "path": path.relative_to(self.vault).as_posix(),
                    "id": meta.get("id"),
                    "trust_level": meta.get("trust_level", "untrusted"),
                    "source_kind": meta.get("source_kind"),
                    "received_at": meta.get("received_at"),
                    "sha256": meta.get("sha256"),
                    "privacy_redactions": int(meta.get("privacy_redactions", 0)),
                }
            )
        return items
