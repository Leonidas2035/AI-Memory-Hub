"""Explicit, inspectable lifecycle services for agent work sessions.

Runtime JSON is deliberately disposable.  Completed episodes, promotion
candidates, and project state are normal Markdown records and remain the
canonical, reviewable history.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import fcntl

from ai_memory_hub.models.records import CodexWorkSession, ProjectStateDelta, PromotionCandidate, ValidationError
from ai_memory_hub.privacy_boundary import DEFAULT_PRIVACY_BOUNDARY
from ai_memory_hub.service import MemoryService

EVENT_TYPES = {"file_read", "file_modified", "command", "test", "decision", "error", "blocker", "task", "commit", "push", "note"}
PROMOTION_POLICIES = {"manual", "safe_auto", "disabled"}
MAX_EVENT_DETAILS = 2_000
SECRET_PATTERNS = [
    (re.compile(r"\b(?:ghp|gho)_[A-Za-z0-9]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{12,}"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)\b(?:OPENAI_API_KEY|AWS_SECRET_ACCESS_KEY|AWS_ACCESS_KEY_ID)\s*=\s*[^\s]+"), "[REDACTED_SECRET_ASSIGNMENT]"),
]


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _today() -> str:
    return date.today().isoformat()


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", value).upper()


def _redact_short_assignments(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _redact_short_assignments(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_short_assignments(v) for v in value]
    if not isinstance(value, str):
        return value
    return re.sub(r"(?i)\b(password|passwd|token|secret|api[_-]?key)\s*[:=]\s*(['\"]?)(?!\[REDACTED)[^\s,'\"]+", r"\1=[REDACTED]", value)


def redact(value: Any) -> Any:
    """Deterministic redaction via PrivacyBoundary plus short assignment fallback."""
    return _redact_short_assignments(DEFAULT_PRIVACY_BOUNDARY.sanitize_value(value))


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[\w-]+", value.casefold(), flags=re.UNICODE))


def token_similarity(left: str, right: str) -> float:
    a, b = _tokens(left), _tokens(right)
    return len(a & b) / len(a | b) if a and b else 0.0


class LifecycleService:
    def __init__(self, memory: MemoryService, *, promotion_policy: str | None = None, significance_threshold: int | None = None):
        promotion_policy = promotion_policy or memory.settings.promotion_policy
        significance_threshold = significance_threshold if significance_threshold is not None else memory.settings.session_significance_threshold
        if promotion_policy not in PROMOTION_POLICIES:
            raise ValidationError(f"unknown promotion policy: {promotion_policy}")
        self.memory, self.promotion_policy = memory, promotion_policy
        self.significance_threshold = significance_threshold
        self.runtime = memory.settings.vault_path / ".runtime" / "short-term" / "sessions"
        self._allocation_lock = memory.settings.vault_path / ".runtime" / "session-allocation.lock"
        self._session_registry_id = "ENT-SESSION-ID-REGISTRY"

    def _session_path(self, session_id: str) -> Path:
        if not re.fullmatch(r"SES-\d{8}-\d{3,}", session_id):
            raise ValidationError("invalid session id")
        return self.runtime / f"{session_id}.json"

    def _next_id(self, prefix: str, directory: Path) -> str:
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        pattern = re.compile(rf"^{re.escape(prefix)}-{day}-(\d+)(?:\.[^.]+)?$", re.IGNORECASE)
        matches = [int(m.group(1)) for path in directory.rglob("*") if (m := pattern.match(path.name))]
        return f"{prefix}-{day}-{max(matches, default=0) + 1:03d}"

    def _known_session_ids(self) -> set[str]:
        """Read both active runtime state and durable Markdown provenance/reservations."""
        pattern = re.compile(r"\bSES-\d{8}-\d{3,}\b", re.IGNORECASE)
        found: set[str] = set()
        for root in (self.runtime, self.memory.settings.vault_path / "memory"):
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if not path.is_file() or path.suffix not in {".json", ".md"}:
                    continue
                try:
                    found.update(match.group(0).upper() for match in pattern.finditer(path.read_text(encoding="utf-8")))
                except OSError:
                    continue
        return found

    def _reserve_session_id(self) -> str:
        """Atomically reserve a globally unique session ID in canonical Markdown.

        The lock serializes local processes.  The registry persists reservations
        across restarts and a scan of durable episode provenance protects legacy
        vaults that predate the registry.
        """
        self._allocation_lock.parent.mkdir(parents=True, exist_ok=True)
        with self._allocation_lock.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                day = datetime.now(timezone.utc).strftime("%Y%m%d")
                pattern = re.compile(rf"^SES-{day}-(\d{{3,}})$")
                known = self._known_session_ids()
                existing = [int(match.group(1)) for value in known if (match := pattern.match(value))]
                number = max(existing, default=0) + 1
                session_id = f"SES-{day}-{number:03d}"
                while session_id in known:
                    number += 1
                    session_id = f"SES-{day}-{number:03d}"
                registry = self.memory.get(self._session_registry_id)
                entry = f"- {session_id} — reserved {_utcnow()}"
                if registry:
                    self.memory.update(self._session_registry_id, body=registry["body"].rstrip() + "\n" + entry)
                else:
                    metadata = {"source_type": "allocator", "source_agent": "ai-memory-hub", "source_reference": "session-lifecycle", "author": "ai-memory-hub", "confidence": 1.0, "verification_status": "verified", "project": "AI-Memory-Hub", "tags": ["session", "registry"]}
                    self.memory.create_typed("entity", self._session_registry_id, "Session ID Registry", "# Reservations\n\n" + entry, metadata)
                return session_id
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _save(self, session: CodexWorkSession) -> None:
        self.runtime.mkdir(parents=True, exist_ok=True)
        self._session_path(session.session_id).write_text(json.dumps(asdict(session), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _load(self, session_id: str) -> CodexWorkSession:
        path = self._session_path(session_id)
        if not path.exists():
            raise ValidationError(f"unknown session: {session_id}")
        return CodexWorkSession(**json.loads(path.read_text(encoding="utf-8")))

    def session_start(self, project: str, objective: str, agent: str = "codex", metadata: dict[str, Any] | None = None,
                      external_session_reference: str | None = None, model: str | None = None) -> dict[str, Any]:
        session = CodexWorkSession(self._reserve_session_id(), project, redact(objective), agent, redact(external_session_reference), redact(model), redact(metadata or {}), _utcnow())
        self._save(session)
        return asdict(session)

    def session_get(self, session_id: str) -> dict[str, Any]:
        return asdict(self._load(session_id))

    def session_record_event(self, session_id: str, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        if event_type not in EVENT_TYPES:
            raise ValidationError(f"unsupported event type: {event_type}")
        session = self._load(session_id)
        if session.status != "active":
            raise ValidationError("cannot record an event for a completed session")
        clean = redact(data)
        details = clean.get("details")
        if isinstance(details, str) and len(details) > MAX_EVENT_DETAILS:
            clean["details"] = details[:MAX_EVENT_DETAILS] + "…[truncated]"
            clean["details_truncated"] = True
        session.events.append({"type": event_type, "at": _utcnow(), "data": clean})
        summary = str(clean.get("summary", clean.get("statement", clean.get("path", clean.get("question", "")))))
        if event_type == "file_read": session.files_examined.append(str(clean.get("path", summary)))
        elif event_type == "file_modified": session.files_modified.append(str(clean.get("path", summary)))
        elif event_type == "command": session.commands_executed.append({k: clean.get(k) for k in ("command", "exit_status", "summary")})
        elif event_type == "test":
            item = {k: clean.get(k) for k in ("command", "name", "exit_status", "summary")}; session.tests_executed.append(item); session.test_results.append(item)
        elif event_type == "decision": session.decisions_made.append(summary)
        elif event_type == "error": session.errors_encountered.append(summary)
        elif event_type == "blocker": session.blockers.append(summary); session.unresolved_questions.append(str(clean.get("question", summary)))
        elif event_type == "task":
            (session.tasks_completed if clean.get("status") == "done" or clean.get("completed") else session.tasks_created).append(str(clean.get("id", summary)))
        elif event_type == "commit":
            session.resulting_commits.append(str(clean.get("commit", summary))); session.resulting_branch = clean.get("branch") or session.resulting_branch
        elif event_type == "push": session.remote_push_status.append(summary)
        elif event_type == "note" and clean.get("next_action"): session.next_recommended_actions.append(str(clean["next_action"]))
        self._save(session)
        return {"session_id": session_id, "event_count": len(session.events), "event": session.events[-1]}

    def is_significant(self, session: CodexWorkSession) -> bool:
        material = {"file_modified", "decision", "error", "blocker", "commit", "push"}
        score = sum(1 for event in session.events if event["type"] in material)
        score += sum(1 for event in session.events if event["type"] == "task" and event["data"].get("created", True))
        score += sum(1 for event in session.events if event["type"] == "test" and event["data"].get("changed", False))
        return score >= self.significance_threshold

    @staticmethod
    def _event_values(session: CodexWorkSession, kind: str) -> list[dict[str, Any]]:
        return [event["data"] for event in session.events if event["type"] == kind]

    def _episode_body(self, session: CodexWorkSession) -> str:
        def items(values: list[str]) -> str:
            return "\n".join(f"- {value}" for value in values) if values else "- None recorded."
        changed = [str(x.get("path", x.get("summary", "modified file"))) for x in self._event_values(session, "file_modified")]
        reads = [str(x.get("path", x.get("summary", "examined file"))) for x in self._event_values(session, "file_read")]
        tests = [f"{x.get('command', x.get('name', 'test'))}: exit {x.get('exit_status', 'unknown')} — {x.get('summary', '')}" for x in self._event_values(session, "test")]
        decisions = [str(x.get("statement", x.get("summary", "decision recorded"))) for x in self._event_values(session, "decision")]
        errors = [str(x.get("summary", x.get("error", "error"))) for x in self._event_values(session, "error")]
        tasks = [str(x.get("id", x.get("summary", "task"))) for x in self._event_values(session, "task")]
        commits = [str(x.get("commit", x.get("summary", "commit"))) for x in self._event_values(session, "commit")]
        pushes = [str(x.get("summary", x.get("status", "push"))) for x in self._event_values(session, "push")]
        notes = [str(x.get("summary", x.get("note", ""))) for x in self._event_values(session, "note")]
        branch = next((x.get("branch") for x in self._event_values(session, "commit") if x.get("branch")), session.metadata.get("branch", "not recorded"))
        return "\n\n".join([
            "# Objective\n\n" + session.objective,
            "# Work Performed\n\n" + items(reads + notes),
            "# Files Changed\n\n" + items(changed),
            "# Tests\n\n" + items(tests),
            "# Decisions\n\n" + items(decisions),
            "# Errors / Failures\n\n" + items(errors),
            "# Tasks\n\n" + items(tasks),
            "# Git Result\n\n" + items([f"Branch: {branch}", *commits, *pushes]),
            "# Open Questions\n\n" + items([str(x.get("question", x.get("summary", ""))) for x in self._event_values(session, "blocker")]),
            "# Next Actions\n\n" + items([str(x.get("next_action", x.get("summary", ""))) for x in self._event_values(session, "note") if x.get("next_action")]),
            "# Provenance\n\nObservable session events captured by AI-Memory-Hub; private chain-of-thought was not captured.",
        ])

    def _candidate(self, episode_id: str, session: CodexWorkSession, event: dict[str, Any]) -> dict[str, Any]:
        data = event["data"]
        kind = str(data.get("knowledge_type", "decision" if event["type"] == "decision" else "verified_fact"))
        statement = str(data.get("statement", data.get("summary", ""))).strip()
        if not statement:
            return {}
        candidate_id = self._next_id("CAND", self.memory.settings.vault_path / "memory" / "promotions")
        verification = str(data.get("verification_status", "pending" if kind != "decision" else "accepted"))
        candidate = PromotionCandidate(candidate_id, episode_id, statement, kind, float(data.get("confidence", 0.8)), verification,
                                       [episode_id], [session.project], list(data.get("tags", [])))
        metadata = {"id": candidate_id, "type": "promotion-candidate", "created": _today(), "updated": _today(),
                    "source_type": "episode", "source_agent": session.agent, "source_reference": episode_id, "author": session.agent,
                    "confidence": candidate.confidence, "verification_status": candidate.verification_status, "project": session.project,
                    "tags": candidate.tags, "status": "pending", "knowledge_type": kind, "source_episode": episode_id}
        self.memory.create(f"memory/promotions/{candidate_id.lower()}.md", metadata, statement[:120],
                           "# Candidate\n\n" + statement + "\n\n# Evidence\n\n- " + episode_id)
        return asdict(candidate)

    def generate_project_state_delta(self, session: CodexWorkSession, episode_id: str) -> ProjectStateDelta:
        modified = self._event_values(session, "file_modified")
        tests = self._event_values(session, "test")
        return ProjectStateDelta(
            implemented_add=[f"{x.get('summary', x.get('path', 'Source updated'))} ({episode_id})" for x in modified],
            known_issues_add=[str(x.get("summary", x.get("error", "error"))) for x in self._event_values(session, "error")],
            blockers_add=[str(x.get("summary", x.get("question", "blocker"))) for x in self._event_values(session, "blocker")],
            decisions_add=[str(x.get("statement", x.get("summary", "decision"))) for x in self._event_values(session, "decision")],
            latest_verification=[f"{x.get('command', x.get('name', 'test'))}: {x.get('summary', 'recorded')}" for x in tests if x.get("exit_status") == 0],
            next_actions=[str(x.get("next_action")) for x in self._event_values(session, "note") if x.get("next_action")],
            last_verified=_today() if modified or tests else None,
        )

    @staticmethod
    def _replace_section(body: str, heading: str, entries: list[str], *, limit: int = 5) -> str:
        if not entries:
            return body
        new = "\n".join(f"- {entry}" for entry in entries[:limit])
        pattern = rf"(?ms)^(## {re.escape(heading)}\n).*?(?=^## |\Z)"
        match = re.search(pattern, body)
        if match:
            old_entries = [line[2:] for line in match.group(0).splitlines()[1:] if line.startswith("- ")]
            merged = list(dict.fromkeys(entries + old_entries))[:limit]
            return body[:match.start()] + f"## {heading}\n\n" + "\n".join(f"- {x}" for x in merged) + "\n\n" + body[match.end():]
        return body.rstrip() + f"\n\n## {heading}\n\n{new}\n"

    @staticmethod
    def _remove_section_items(body: str, heading: str, entries: list[str]) -> str:
        if not entries:
            return body
        pattern = rf"(?ms)^(## {re.escape(heading)}\n).*?(?=^## |\Z)"
        match = re.search(pattern, body)
        if not match:
            return body
        retained = [line for line in match.group(0).splitlines()[1:] if not (line.startswith("- ") and line[2:] in entries)]
        return body[:match.start()] + match.group(0).splitlines()[0] + "\n\n" + "\n".join(retained).strip() + "\n\n" + body[match.end():]

    @staticmethod
    def validate_project_state_delta(delta: ProjectStateDelta) -> None:
        for name, value in asdict(delta).items():
            if name == "last_verified":
                if value is not None and not isinstance(value, str): raise ValidationError("last_verified must be a date string")
            elif not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
                raise ValidationError(f"invalid project-state delta field: {name}")

    def apply_project_state_delta(self, project: str, delta: ProjectStateDelta, *, source_agent: str = "codex") -> dict[str, Any]:
        self.validate_project_state_delta(delta)
        state_id = f"PRJ-{_slug(project)}"
        state = self.memory.get(state_id)
        if not state:
            metadata = {"id": state_id, "type": "project-state", "created": _today(), "updated": _today(), "source_type": "episode",
                        "source_agent": source_agent, "source_reference": "session-lifecycle", "author": source_agent, "confidence": 0.8,
                        "verification_status": "verified", "project": project, "tags": ["project-state"]}
            self.memory.create(f"memory/project-state/{project}/current-state.md", metadata, "Current State", "## Implemented\n\n- No verified implementation recorded yet.\n")
            state = self.memory.get(state_id)
        body = state["body"]
        body = self._replace_section(body, "Implemented", delta.implemented_add)
        body = self._remove_section_items(body, "Implemented", delta.implemented_remove)
        body = self._replace_section(body, "In Progress", delta.in_progress_add)
        body = self._replace_section(body, "Known Issues", delta.known_issues_add)
        body = self._remove_section_items(body, "Known Issues", delta.known_issues_resolve)
        body = self._replace_section(body, "Blockers", delta.blockers_add)
        body = self._remove_section_items(body, "Blockers", delta.blockers_resolve)
        body = self._replace_section(body, "Latest Decisions", delta.decisions_add)
        body = self._replace_section(body, "Latest Verification", delta.latest_verification)
        body = self._replace_section(body, "Next Actions", delta.next_actions)
        if delta.last_verified:
            body = self._replace_section(body, "Last Verified", [delta.last_verified], limit=1)
        return self.memory.update(state_id, metadata={"source_reference": "session-lifecycle", "source_agent": source_agent, "author": source_agent}, body=body)

    def session_complete(self, session_id: str, *, status: str = "completed", force_episode: bool = False,
                         generate_candidates: bool = True, sync_project_state: bool = True) -> dict[str, Any]:
        session = self._load(session_id)
        if session.status != "active":
            raise ValidationError("session is already completed")
        session.status, session.completed_at = status, _utcnow()
        self._save(session)
        if not (force_episode or self.is_significant(session)):
            return {"session": asdict(session), "episode": None, "reason": "transient: significance threshold not met", "candidates": []}
        episode_id = self._next_id("EP", self.memory.settings.vault_path / "memory" / "episodic")
        commits = self._event_values(session, "commit")
        metadata = {"id": episode_id, "type": "episodic", "created": _today(), "updated": _today(), "source_type": "agent", "source_agent": session.agent,
                    "source_reference": session.session_id, "author": session.agent, "confidence": 1.0, "verification_status": "verified", "project": session.project,
                    "status": status, "git_branch": next((x.get("branch") for x in commits if x.get("branch")), None),
                    "git_commit": next((x.get("commit") for x in commits if x.get("commit")), None), "tags": ["codex", "session"]}
        self.memory.create(f"memory/episodic/{_today()[:4]}/{_today()[5:7]}/{episode_id.lower()}.md", metadata, session.objective[:120], self._episode_body(session))
        candidates = [self._candidate(episode_id, session, event) for event in session.events if event["type"] in {"decision", "note"}] if generate_candidates and self.promotion_policy != "disabled" else []
        candidates = [candidate for candidate in candidates if candidate]
        delta = self.generate_project_state_delta(session, episode_id)
        state = self.apply_project_state_delta(session.project, delta, source_agent=session.agent) if sync_project_state else None
        return {"session": asdict(session), "episode": self.memory.get(episode_id), "project_state": state, "project_state_delta": asdict(delta), "candidates": candidates}

    def list_candidates(self, project: str | None = None) -> list[dict[str, Any]]:
        items = []
        for path in self.memory.store.iter_markdown_files():
            record = self.memory.store.parse(path.relative_to(self.memory.store.vault))
            if record.type == "promotion-candidate" and (not project or record.metadata.get("project") == project):
                items.append({"id": record.id, "title": record.title, "metadata": record.metadata, "body": record.body})
        return sorted(items, key=lambda x: x["id"])

    def promotion_review(self, candidate_id: str, *, duplicate_threshold: float = 0.72, conflict_threshold: float = 0.45) -> dict[str, Any]:
        candidate = self.memory.get(candidate_id)
        if not candidate or candidate["metadata"].get("type") != "promotion-candidate":
            raise ValidationError("promotion candidate not found")
        statement = candidate["title"]
        related: list[tuple[str, float, dict[str, Any], str]] = []
        for path in self.memory.store.iter_markdown_files():
            record = self.memory.store.parse(path.relative_to(self.memory.store.vault))
            if record.type != "semantic" or record.metadata.get("project") != candidate["metadata"].get("project"):
                continue
            score = token_similarity(statement, record.title + " " + record.body)
            if score >= conflict_threshold:
                related.append((record.id, score, record.metadata, record.title + " " + record.body))
        related.sort(key=lambda x: (-x[1], x[0]))
        exact = next((item for item in related if item[1] >= duplicate_threshold), None)
        opposite = bool(exact) and (any(word in statement.casefold() for word in (" not ", "never", "cannot")) != any(word in exact[3].casefold() for word in (" not ", "never", "cannot")))
        action = "REJECT_DUPLICATE" if exact and not opposite else "CONFLICT" if exact and opposite else "LINK" if related else "CREATE"
        return {"candidate_id": candidate_id, "action": action, "duplicate_threshold": duplicate_threshold, "conflict_threshold": conflict_threshold,
                "related": [{"id": x[0], "similarity": round(x[1], 4)} for x in related]}

    def promotion_apply(self, candidate_id: str, *, semantic_id: str | None = None, approve: bool = False) -> dict[str, Any]:
        if self.promotion_policy == "disabled":
            raise ValidationError("promotion is disabled")
        candidate = self.memory.get(candidate_id)
        if not candidate: raise ValidationError("promotion candidate not found")
        kind, verification = candidate["metadata"].get("knowledge_type"), candidate["metadata"].get("verification_status")
        if self.promotion_policy == "manual" and not approve:
            raise ValidationError("manual policy requires explicit approval")
        if self.promotion_policy == "safe_auto" and not approve and not (kind == "verified_fact" and verification == "verified"):
            raise ValidationError("safe_auto only promotes verified facts; approval is required")
        if kind == "hypothesis" and verification == "verified":
            verification = "pending"
        review = self.promotion_review(candidate_id)
        if review["action"] in {"REJECT_DUPLICATE", "CONFLICT"}:
            self.memory.update(candidate_id, metadata={"status": review["action"].lower(), "conflicts_with": [x["id"] for x in review["related"]]})
            return {"promoted": False, **review}
        semantic_id = semantic_id or self._next_id("SEM", self.memory.settings.vault_path / "memory" / "semantic")
        metadata = {"id": semantic_id, "type": "semantic", "knowledge_type": kind, "created": _today(), "updated": _today(), "source_type": "episode",
                    "source_agent": candidate["metadata"].get("source_agent", "codex"), "source_reference": candidate_id, "author": "codex",
                    "confidence": candidate["metadata"].get("confidence", 0.8), "verification_status": verification,
                    "project": candidate["metadata"].get("project"), "tags": candidate["metadata"].get("tags", []), "related_memory": [candidate_id]}
        result = self.memory.create(f"memory/semantic/{semantic_id.lower()}.md", metadata, candidate["title"], candidate["body"])
        self.memory.update(candidate_id, metadata={"status": "promoted", "semantic_id": semantic_id})
        return {"promoted": True, "semantic": result, "review": review}

    def build_context_bundle(self, project: str, query: str, limits: dict[str, int] | None = None,
                             symbol: str | None = None, market: str | None = None, timeframe: str | None = None) -> dict[str, Any]:
        limits = {"max_total_chars": 8000, "max_records": 16, "max_episode_records": 3, "max_semantic_records": 5, "max_decisions": 5, "max_tasks": 4, **(limits or {})}
        authority = ["accepted decision", "verified semantic memory", "current project state", "verified recent episode", "active task", "assumption", "hypothesis"]
        state = self.memory.get(f"PRJ-{_slug(project)}")
        found = self.memory.search_memory(query, project=project, limit=limits["max_records"] * 3)
        sections: dict[str, list[dict[str, Any]]] = {"PROJECT_STATE": [], "DECISIONS": [], "SEMANTIC_MEMORY": [], "RECENT_EPISODES": [], "ACTIVE_TASKS": [], "KNOWN_BLOCKERS": [], "MARKET_RESEARCH": [], "DATASETS": [], "FEATURE_SETS": [], "BACKTEST_EVIDENCE": [], "TRADING_HYPOTHESES": []}
        if state: sections["PROJECT_STATE"].append(self._context_item(state))
        caps = {"decision": ("DECISIONS", limits["max_decisions"]), "semantic": ("SEMANTIC_MEMORY", limits["max_semantic_records"]), "episodic": ("RECENT_EPISODES", limits["max_episode_records"]), "task": ("ACTIVE_TASKS", limits["max_tasks"]), "research": ("MARKET_RESEARCH", limits["max_episode_records"])}
        for result in found:
            category = caps.get(result["type"])
            if not category or len(sections[category[0]]) >= category[1]: continue
            item = self.memory.get(result["id"])
            if not item: continue
            metadata = item["metadata"]
            if result["type"] == "research" and (symbol and metadata.get("symbol") != symbol or market and metadata.get("market") != market or timeframe and metadata.get("timeframe") != timeframe):
                continue
            if result["type"] == "research":
                lookup={"market_dataset":"DATASETS","feature_set":"FEATURE_SETS","backtest_evidence":"BACKTEST_EVIDENCE","trading_hypothesis":"TRADING_HYPOTHESES","market_observation":"MARKET_RESEARCH","market_analysis":"MARKET_RESEARCH"}; target=lookup.get(metadata.get("research_type"))
                if not target: continue
                if len(sections[target]) < limits["max_episode_records"]: sections[target].append(self._context_item(item))
                continue
            if result["type"] == "decision" and item["metadata"].get("verification_status") != "accepted": continue
            if result["type"] == "task" and item["metadata"].get("status") not in {"active", "blocked", "ready"}: continue
            sections[category[0]].append(self._context_item(item))
            if result["type"] == "task" and item["metadata"].get("status") == "blocked": sections["KNOWN_BLOCKERS"].append(self._context_item(item))
        used = 0
        record_count = 0
        for name in sections:
            kept = []
            for item in sections[name]:
                size = len(json.dumps(item, ensure_ascii=False))
                if used + size <= limits["max_total_chars"] and record_count < limits["max_records"]:
                    kept.append(item); used += size; record_count += 1
            sections[name] = kept
        return {"project": project, "query": query, "authority_order": authority, "ranking_weights": {"lexical": 1.0, "recency": 0.10, "project": 0.20, "decision_authority": "accepted decisions are retained before recency"}, "limits": limits, "total_chars": used, "sections": sections}

    @staticmethod
    def _context_item(item: dict[str, Any]) -> dict[str, Any]:
        meta = item["metadata"]
        state = "fresh"
        today = _today()
        if meta.get("valid_until") and str(meta["valid_until"]) < today: state = "expired"
        elif meta.get("stale_after") and str(meta["stale_after"]) < today: state = "stale"
        elif meta.get("conflicts_with"): state = "conflicting"
        elif meta.get("verification_status") not in {"verified", "accepted"}: state = "unverified"
        return {"id": item["id"], "title": item["title"], "path": item["path"], "status": state, "verification_status": meta.get("verification_status"), "excerpt": item["body"][:700]}
