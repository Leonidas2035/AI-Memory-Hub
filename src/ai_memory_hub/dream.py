"""Deterministic zero-LLM dream consolidation engine (hermes_dream).

Scans ONLY trusted sources (memory/episodic/, memory/decisions/, optional raw/
JSONL/MD audit files), strictly skips inbox/quarantine/ and untrusted records,
creates only PROPOSED promotion candidates (never ACTIVE rules), and reports
stale non-pinned active rules as archive candidates.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from ai_memory_hub.models.records import MemoryRecord, ValidationError
from ai_memory_hub.policy_lint import has_concrete_citation
from ai_memory_hub.privacy_boundary import DEFAULT_PRIVACY_BOUNDARY, PrivacyBoundary
from ai_memory_hub.snapshots import SnapshotManager, is_active_or_pinned
from ai_memory_hub.storage.markdown import MarkdownStore

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "not", "but", "have", "has", "had", "into", "onto", "when", "then", "also",
        "use", "used", "using", "only", "must", "should", "can", "will", "per",
    }
)
_GENERIC_TAGS = frozenset(
    {"codex", "session", "test", "decision", "episodic", "semantic", "hermes", "auto", "note", "dream"}
)
_CITATION_TEXT_RE = re.compile(
    r"(?i)(?:\b[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.[A-Za-z0-9]{1,8}(?::\d+|#L\d+)?\b"
    r"|\b(?:commit(?:_sha)?|snapshot_id|evidence_ref)\s*[:=]\s*\S+"
    r"|\b[0-9a-f]{40}\b"
    r"|\bPR\s*#\d+\b"
    r"|\b(?:EP|DEC|SEM|SES|OBS|RES|HYP|SNAP|CAND)-\d{4}[A-Za-z0-9_-]*\b)"
)


def _today_date() -> date:
    return date.today()


def _utcnow_str() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_tokens(text: str) -> frozenset[str]:
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9_]+", text.casefold())
        if len(tok) >= 3 and tok not in _STOPWORDS
    }
    return frozenset(tokens)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _fingerprint(key: str) -> str:
    normalized = " ".join(re.findall(r"[a-z0-9_:-]+", key.casefold()))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class _EvidenceItem:
    source_id: str
    source_path: str
    statement: str
    pattern_key: str | None
    tags: frozenset[str]
    tokens: frozenset[str]
    has_citation: bool
    project: str
    source_ref: str


class DreamEngine:
    """100% deterministic, zero-LLM recurring-pattern consolidator."""

    def __init__(
        self,
        vault: Path,
        *,
        boundary: PrivacyBoundary | None = None,
        snapshots: SnapshotManager | None = None,
    ) -> None:
        self.vault = vault.resolve()
        self.boundary = boundary or DEFAULT_PRIVACY_BOUNDARY
        self.store = MarkdownStore(self.vault, boundary=self.boundary)
        self.snapshots = snapshots or SnapshotManager(self.vault, boundary=self.boundary)

    def _is_quarantined_or_untrusted_path(self, path: Path) -> bool:
        try:
            rel = path.resolve().relative_to(self.vault).as_posix().casefold()
        except ValueError:
            return True
        return rel.startswith("inbox/quarantine/") or "/quarantine/" in rel

    def _collect_trusted_evidence(self) -> tuple[list[_EvidenceItem], int]:
        items: list[_EvidenceItem] = []
        skipped_untrusted = 0

        # 1. memory/episodic/ and memory/decisions/
        for subdir in ("memory/episodic", "memory/decisions"):
            root = self.vault / subdir
            if not root.exists():
                continue
            for path in sorted(root.rglob("*.md")):
                if path.name == "README.md":
                    continue
                if self._is_quarantined_or_untrusted_path(path):
                    skipped_untrusted += 1
                    continue
                rel = path.relative_to(self.vault).as_posix()
                try:
                    record = self.store.parse(rel)
                except ValidationError:
                    continue
                trust = str(record.metadata.get("trust_level", "trusted")).strip().casefold()
                if trust == "untrusted":
                    skipped_untrusted += 1
                    continue
                statement = str(record.metadata.get("pattern_statement") or record.title).strip()
                if not statement:
                    continue
                pkey_raw = record.metadata.get("pattern_key")
                pattern_key = str(pkey_raw).strip().casefold() if pkey_raw else None
                raw_tags = record.metadata.get("tags") or []
                tags = frozenset(
                    str(t).strip().casefold()
                    for t in raw_tags
                    if isinstance(t, str) and str(t).strip().casefold() not in _GENERIC_TAGS
                )
                cited = has_concrete_citation(record)
                src_ref = str(record.metadata.get("source_reference") or record.id).strip()
                items.append(
                    _EvidenceItem(
                        source_id=record.id,
                        source_path=rel,
                        statement=statement,
                        pattern_key=pattern_key,
                        tags=tags,
                        tokens=_normalize_tokens(statement),
                        has_citation=cited,
                        project=str(record.metadata.get("project") or "AI-Memory-Hub"),
                        source_ref=src_ref,
                    )
                )

        # 2. Optional raw/ JSONL/MD audit files (strictly skip untrusted/quarantine).
        raw_root = self.vault / "raw"
        if raw_root.exists():
            for path in sorted(raw_root.rglob("*")):
                if not path.is_file():
                    continue
                if self._is_quarantined_or_untrusted_path(path):
                    skipped_untrusted += 1
                    continue
                rel = path.relative_to(self.vault).as_posix()
                if path.suffix == ".jsonl":
                    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                        if not line.strip():
                            continue
                        try:
                            payload = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(payload, dict):
                            continue
                        trust = str(payload.get("trust_level", "trusted")).strip().casefold()
                        if trust == "untrusted":
                            skipped_untrusted += 1
                            continue
                        statement = str(payload.get("statement") or payload.get("summary") or "").strip()
                        if not statement:
                            continue
                        pkey_raw = payload.get("pattern_key")
                        pattern_key = str(pkey_raw).strip().casefold() if pkey_raw else None
                        src_ref = str(payload.get("source_reference") or payload.get("citation") or "").strip()
                        cited = bool(_CITATION_TEXT_RE.search(src_ref)) or bool(_CITATION_TEXT_RE.search(statement))
                        src_id = str(payload.get("id") or f"{rel}:L{line_no}")
                        tags = frozenset(
                            str(t).strip().casefold()
                            for t in (payload.get("tags") or [])
                            if isinstance(t, str) and str(t).strip().casefold() not in _GENERIC_TAGS
                        )
                        items.append(
                            _EvidenceItem(
                                source_id=src_id,
                                source_path=f"{rel}:L{line_no}",
                                statement=statement,
                                pattern_key=pattern_key,
                                tags=tags,
                                tokens=_normalize_tokens(statement),
                                has_citation=cited,
                                project=str(payload.get("project") or "AI-Memory-Hub"),
                                source_ref=src_ref or f"{rel}:L{line_no}",
                            )
                        )

        return items, skipped_untrusted

    def _load_existing_knowledge(self) -> tuple[set[str], list[frozenset[str]], set[str], list[frozenset[str]]]:
        """Return (active_fps, active_tokens, rejected_fps, rejected_tokens) for dedup/suppression."""
        active_fps: set[str] = set()
        active_tokens: list[frozenset[str]] = []
        rejected_fps: set[str] = set()
        rejected_tokens: list[frozenset[str]] = []

        for path in sorted(self.store.iter_markdown_files()):
            rel = path.relative_to(self.vault).as_posix()
            try:
                record = self.store.parse(rel)
            except ValidationError:
                continue
            status = str(record.metadata.get("status", "")).strip().casefold()
            fp = record.metadata.get("pattern_fingerprint")
            pk = record.metadata.get("pattern_key")
            tokens = _normalize_tokens(record.title)

            if status == "rejected":
                if isinstance(fp, str) and fp:
                    rejected_fps.add(fp)
                if isinstance(pk, str) and pk:
                    rejected_fps.add(_fingerprint(pk))
                rejected_fps.add(_fingerprint(record.title))
                if tokens:
                    rejected_tokens.append(tokens)
            elif record.type in {"semantic", "promotion-candidate"}:
                if isinstance(fp, str) and fp:
                    active_fps.add(fp)
                if isinstance(pk, str) and pk:
                    active_fps.add(_fingerprint(pk))
                active_fps.add(_fingerprint(record.title))
                if tokens:
                    active_tokens.append(tokens)

        return active_fps, active_tokens, rejected_fps, rejected_tokens

    def _cluster_items(self, items: list[_EvidenceItem]) -> list[tuple[str, list[_EvidenceItem]]]:
        """Deterministically cluster cited evidence items by pattern_key or token Jaccard."""
        by_key: dict[str, list[_EvidenceItem]] = {}
        unkeyed: list[_EvidenceItem] = []

        for item in items:
            if not item.has_citation:
                continue
            if item.pattern_key:
                by_key.setdefault(item.pattern_key, []).append(item)
            else:
                unkeyed.append(item)

        clusters: list[tuple[str, list[_EvidenceItem]]] = sorted(by_key.items(), key=lambda kv: kv[0])

        # Greedy deterministic clustering for unkeyed items using Jaccard similarity >= 0.55.
        token_clusters: list[tuple[frozenset[str], list[_EvidenceItem]]] = []
        for item in unkeyed:
            if not item.tokens:
                continue
            placed = False
            for idx, (anchor_tokens, group) in enumerate(token_clusters):
                if _jaccard(anchor_tokens, item.tokens) >= 0.55:
                    group.append(item)
                    placed = True
                    break
            if not placed:
                token_clusters.append((item.tokens, [item]))

        for anchor_tokens, group in token_clusters:
            label = " ".join(sorted(anchor_tokens)[:6])
            clusters.append((label, group))

        return clusters

    def _next_candidate_id(self) -> str:
        day = _today_date().strftime("%Y%m%d")
        promo_dir = self.vault / "memory" / "promotions"
        pattern = re.compile(rf"^CAND-{day}-(\d+)(?:\.md)?$", re.IGNORECASE)
        existing = (
            [int(m.group(1)) for p in promo_dir.rglob("*.md") if (m := pattern.match(p.stem))]
            if promo_dir.exists()
            else []
        )
        seq = max(existing, default=0) + 1
        return f"CAND-{day}-{seq:03d}"

    def _find_archive_candidates(self, stale_days: int) -> list[dict[str, Any]]:
        today = _today_date()
        candidates: list[dict[str, Any]] = []
        for path in sorted(self.store.iter_markdown_files()):
            rel = path.relative_to(self.vault).as_posix()
            try:
                record = self.store.parse(rel)
            except ValidationError:
                continue
            if not is_active_or_pinned(record):
                continue
            if record.metadata.get("pinned") is True:
                continue  # NEVER auto-flag or delete pinned invariants.
            raw_date = str(record.metadata.get("last_verified") or record.metadata.get("updated") or "")
            try:
                rec_date = date.fromisoformat(raw_date[:10])
            except ValueError:
                continue
            age = (today - rec_date).days
            if age > stale_days:
                candidates.append(
                    {
                        "id": record.id,
                        "path": rel,
                        "title": record.title,
                        "last_updated": raw_date[:10],
                        "age_days": age,
                    }
                )
        return candidates

    def run(
        self,
        *,
        min_evidence: int = 3,
        stale_days: int = 90,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Execute one deterministic zero-LLM dream consolidation pass."""
        if min_evidence < 1:
            raise ValidationError("min_evidence must be >= 1")
        items, skipped_untrusted = self._collect_trusted_evidence()
        active_fps, active_tokens, rejected_fps, rejected_tokens = self._load_existing_knowledge()
        clusters = self._cluster_items(items)

        pending_writes: list[tuple[str, MemoryRecord, dict[str, Any]]] = []
        proposed: list[dict[str, Any]] = []
        suppressed_rejected: list[dict[str, Any]] = []
        suppressed_duplicate: list[dict[str, Any]] = []
        blocked_by_privacy: list[dict[str, Any]] = []

        for key, group in clusters:
            # Deduplicate independent primary sources by source_id.
            unique_sources: dict[str, _EvidenceItem] = {}
            for item in group:
                unique_sources.setdefault(item.source_id, item)
            if len(unique_sources) < min_evidence:
                continue

            ordered = sorted(unique_sources.values(), key=lambda x: x.source_id)
            representative = ordered[0]
            fp = _fingerprint(key)
            rep_tokens = _normalize_tokens(representative.statement)

            # Suppression against rejected candidates.
            if fp in rejected_fps or any(_jaccard(rep_tokens, rt) >= 0.72 for rt in rejected_tokens):
                suppressed_rejected.append({"pattern_key": key, "fingerprint": fp, "evidence_count": len(ordered)})
                continue

            # Deduplication against existing active/proposed records.
            if fp in active_fps or any(_jaccard(rep_tokens, at) >= 0.72 for at in active_tokens):
                suppressed_duplicate.append({"pattern_key": key, "fingerprint": fp, "evidence_count": len(ordered)})
                continue

            # Build candidate record (status: proposed, NEVER active).
            candidate_id = f"PENDING-{len(pending_writes) + 1}"
            source_ids = [item.source_id for item in ordered]
            evidence_lines = [f"- `{item.source_id}` ({item.source_path}): {item.statement}" for item in ordered]
            body = "\n".join(
                [
                    "## Candidate Pattern",
                    "",
                    representative.statement,
                    "",
                    "## Supporting Evidence",
                    "",
                    *evidence_lines,
                    "",
                    "## Consolidation Metadata",
                    "",
                    f"- Engine: `hermes_dream` (zero-LLM deterministic)",
                    f"- Pattern key: `{key}`",
                    f"- Fingerprint: `{fp}`",
                    f"- Independent evidence count: {len(ordered)}",
                ]
            )
            privacy_report = self.boundary.check(
                representative.statement + "\n" + body,
                location=f"dream:{key}",
                project=representative.project,
            )
            if not privacy_report.allowed:
                blocked_by_privacy.append(
                    {
                        "pattern_key": key,
                        "fingerprint": fp,
                        "reason": self.boundary.format_rejection_message(privacy_report),
                    }
                )
                continue

            meta = {
                "id": candidate_id,
                "type": "promotion-candidate",
                "knowledge_type": "verified_fact",
                "created": _today_date().isoformat(),
                "updated": _today_date().isoformat(),
                "source_type": "dream",
                "source_agent": "hermes_dream",
                "source_reference": source_ids[0],
                "author": "hermes_dream",
                "confidence": round(min(0.95, 0.5 + 0.1 * len(ordered)), 2),
                "verification_status": "pending",
                "status": "proposed",
                "project": representative.project,
                "tags": sorted(set().union(*(i.tags for i in ordered)))[:8],
                "pattern_key": key,
                "pattern_fingerprint": fp,
                "evidence_count": len(ordered),
                "sources": source_ids,
            }
            record = MemoryRecord.create(meta, representative.statement[:120], body)
            pending_writes.append((key, record, {"pattern_key": key, "fingerprint": fp, "sources": source_ids, "title": record.title}))
            active_fps.add(fp)

        snapshot_id: str | None = None
        if pending_writes and not dry_run:
            snap = self.snapshots.create_snapshot(reason="dream-pre-write")
            snapshot_id = snap["snapshot_id"]

        for _, record, info in pending_writes:
            if dry_run:
                proposed.append({"id": "DRY_RUN", "status": "proposed", **info})
                continue
            cand_id = self._next_candidate_id()
            meta = {**record.metadata, "id": cand_id}
            real_record = MemoryRecord.create(meta, record.title, record.body)
            rel_path = f"memory/promotions/{cand_id.lower()}.md"
            written = self.store.write(rel_path, real_record)
            proposed.append({"id": written.id, "path": written.path, "status": "proposed", **info})

        archive_candidates = self._find_archive_candidates(stale_days)
        return {
            "zero_llm": True,
            "dry_run": dry_run,
            "ran_at": _utcnow_str(),
            "min_evidence": min_evidence,
            "stale_days": stale_days,
            "snapshot_id": snapshot_id,
            "sources_scanned": len(items),
            "skipped_untrusted": skipped_untrusted,
            "proposed_candidates": proposed,
            "suppressed_rejected": suppressed_rejected,
            "suppressed_duplicate": suppressed_duplicate,
            "blocked_by_privacy": blocked_by_privacy,
            "archive_candidates": archive_candidates,
        }
