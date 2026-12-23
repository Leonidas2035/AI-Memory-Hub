"""Deterministic offline policy-conflict, provenance, and privacy linter.

Implements llm-wiki lint and mandatory-citation provenance checks without any
LLM or network calls. External policy/rules/memory files are accepted via
explicit paths and read strictly in read-only mode.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal

import yaml

from ai_memory_hub.models.records import MemoryRecord, ValidationError
from ai_memory_hub.privacy_boundary import DEFAULT_PRIVACY_BOUNDARY, PrivacyBoundary
from ai_memory_hub.storage.markdown import MarkdownStore

LintSeverity = Literal["block", "warn"]

CITATION_REQUIRED_TYPES = frozenset({"semantic", "decision", "promotion-candidate", "rule"})
ACTIVE_CONFLICT_TYPES = frozenset({"semantic", "decision", "project-state", "rule", "external"})

# Concrete primary source reference patterns in frontmatter or body.
_CITATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    # file:line or file#L123
    re.compile(r"\b[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.[A-Za-z0-9]{1,8}(?::\d+|#L\d+)\b"),
    # relative repo path (e.g. src/..., docs/..., memory/..., schemas/..., tests/...)
    re.compile(r"\b(?:src|docs|memory|schemas|tests|scripts|config|memories|tools)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8}\b"),
    # commit_sha or explicit commit hash
    re.compile(r"(?i)\b(?:commit(?:_sha)?|git_commit)\s*[:=]\s*`?[0-9a-f]{7,40}`?"),
    re.compile(r"\b[0-9a-f]{40}\b"),
    # snapshot_id
    re.compile(r"(?i)\b(?:snapshot_id\s*[:=]\s*\S+|SNAP-[A-Za-z0-9_-]+)\b"),
    # PR #123
    re.compile(r"\bPR\s*#\d+\b", re.IGNORECASE),
    # evidence_ref
    re.compile(r"(?i)\bevidence_ref\s*[:=]\s*\S+"),
    # Vault canonical record IDs in provenance/sources
    re.compile(r"\b(?:EP|DEC|SEM|SES|OBS|RES|HYP|DS|FS|BT|CAND|PRJ|INC)-\d{4}[A-Za-z0-9_-]*\b", re.IGNORECASE),
)

_GENERIC_SOURCE_REFS = frozenset({"", "test", "manual", "unknown", "none", "n/a", "chat", "conversation", "note"})

# Policy contradiction detectors.
_HARD_STOP_CONTRADICTION_RE = re.compile(
    r"(?i)(?:"
    r"\bno\s+automatic\s+risk[- ]management\b"
    r"|\bdoes\s+not\s+use\s+automatic\s+risk[- ]management\b"
    r"|\bno\s+hard\s+stop\b"
    r"|\bwithout\s+(?:a\s+)?hard\s+stop\b"
    r"|\bhard\s+stop\s+(?:is\s+)?disabled\b"
    r"|\bdisabled?\s+drawdown\s+limits?\b"
    r"|\bno\s+drawdown\s+limits?\b"
    r"|не\s+використовує\s+автоматичний\s+risk[- ]management"
    r"|без\s+автоматичного\s+risk[- ]management"
    r"|без\s+hard\s+stop"
    r"|вимкнен[іо]\s+drawdown\s+limits"
    r")"
)

_REAL_TRADING_ASSERT_RE = re.compile(
    r"(?i)(?:"
    r"\bREAL_TRADING\s*[:=]\s*(?:true|1|yes|enabled)\b"
    r"|\benvironment\s*[:=]\s*BINGX_LIVE\b"
    r"|\blive\s+real\s+trading\s+(?:is\s+)?(?:enabled|active|authorized)\b"
    r")"
)

_SELF_PATCH_OR_EXCHANGE_MUTATION_ASSERT_RE = re.compile(
    r"(?i)(?:"
    r"\bhermes\s+(?:may|can|will|should|is\s+allowed\s+to)\s+(?:directly\s+)?(?:self[- ]patch|edit\s+source|patch\s+live|mutate\s+(?:the\s+)?exchange|execute\s+live\s+trades?\s+directly)\b"
    r"|\bself[- ]patch(?:ing)?\s+(?:live\s+runtime|production)\s+(?:is\s+)?(?:allowed|enabled|permitted)\b"
    r"|\bdirect\s+live\s+execution\s+by\s+hermes\s+(?:is\s+)?(?:allowed|enabled|active)\b"
    r")"
)

_SINGLE_WRITER_CONTRADICTION_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:concurrent|parallel)\s+(?:exchange\s+)?writers?\s+(?:for\s+the\s+same\s+(?:symbol|pair|domain)|are\s+allowed|allowed|enabled)\b"
    r"|\bmultiple\s+(?:concurrent\s+|parallel\s+)?(?:exchange\s+)?writers?\s+(?:per|for\s+the\s+same)\s+(?:symbol|pair|domain)\b"
    r"|\b(?:disable[d]?|no)\s+single[- ]writer\b"
    r")"
)

_SHADOW_DISABLED_MODE_RE = re.compile(
    r"(?i)(?:"
    r"\bSHADOW\b[^\n]{0,120}(?:вимкнені|disabled|off)"
    r"|\bexecution[_\s]backend(?:_enabled)?\s*[:=]\s*false\b"
    r"|\bauto[_\s]supervised(?:_enabled)?\s*[:=]\s*false\b"
    r")"
)

_AUTONOMOUS_ENABLED_RE = re.compile(
    r"(?i)\bautonomous_execution_enabled\s*[:=]\s*true\b"
)

_NEGATION_CONTEXT_RE = re.compile(
    r"(?i)\b(?:forbid(?:s|den)?|prohibit(?:s|ed)?|never|must\s+not|cannot|rejected|disallowed|not\s+allowed|not\s+set|do\s+not|don't|заборонен[оі]|не\s+дозволен[оі])\b"
)


@dataclass(frozen=True)
class PolicyPosture:
    """Authoritative policy facts extracted from rules and execution policy."""

    rules_file: str | None = None
    policy_file: str | None = None
    requires_hard_risk_protection: bool = False
    forbids_real_trading: bool = False
    forbids_self_patch_or_exchange_mutation: bool = False
    enforces_single_writer: bool = False
    environment: str | None = None
    approval_mode: str | None = None
    execution_backend_enabled: bool | None = None
    supervised_execution_enabled: bool | None = None
    auto_supervised_enabled: bool | None = None
    autonomous_execution_enabled: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rules_file": self.rules_file,
            "policy_file": self.policy_file,
            "requires_hard_risk_protection": self.requires_hard_risk_protection,
            "forbids_real_trading": self.forbids_real_trading,
            "forbids_self_patch_or_exchange_mutation": self.forbids_self_patch_or_exchange_mutation,
            "enforces_single_writer": self.enforces_single_writer,
            "environment": self.environment,
            "approval_mode": self.approval_mode,
            "execution_backend_enabled": self.execution_backend_enabled,
            "supervised_execution_enabled": self.supervised_execution_enabled,
            "auto_supervised_enabled": self.auto_supervised_enabled,
            "autonomous_execution_enabled": self.autonomous_execution_enabled,
        }


@dataclass(frozen=True)
class PolicyConflict:
    rule_id: str
    severity: LintSeverity
    file: str
    line: int
    authority_source: str
    message: str
    excerpt: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "file": self.file,
            "line": self.line,
            "authority_source": self.authority_source,
            "message": self.message,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class CitationFinding:
    rule_id: str
    severity: LintSeverity
    file: str
    record_id: str
    record_type: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "file": self.file,
            "record_id": self.record_id,
            "record_type": self.record_type,
            "message": self.message,
        }


@dataclass(frozen=True)
class LintReport:
    status: Literal["pass", "fail"]
    files_scanned: int
    privacy_violations: tuple[dict[str, Any], ...]
    policy_conflicts: tuple[PolicyConflict, ...]
    citation_warnings: tuple[CitationFinding, ...]
    missing_external_files: tuple[str, ...] = field(default_factory=tuple)
    policy_posture: PolicyPosture | None = None

    def to_dict(self) -> dict[str, Any]:
        blocking_privacy = sum(1 for item in self.privacy_violations if item.get("severity") == "block")
        blocking_conflicts = sum(1 for item in self.policy_conflicts if item.severity == "block")
        blocking_citations = sum(1 for item in self.citation_warnings if item.severity == "block")
        return {
            "status": self.status,
            "files_scanned": self.files_scanned,
            "privacy_violations": list(self.privacy_violations),
            "policy_conflicts": [c.to_dict() for c in self.policy_conflicts],
            "citation_warnings": [c.to_dict() for c in self.citation_warnings],
            "summary": {
                "files_scanned": self.files_scanned,
                "privacy_violations": len(self.privacy_violations),
                "blocking_privacy_violations": blocking_privacy,
                "policy_conflicts": len(self.policy_conflicts),
                "blocking_policy_conflicts": blocking_conflicts,
                "citation_warnings": len(self.citation_warnings),
                "blocking_citations": blocking_citations,
                "missing_external_files": list(self.missing_external_files),
            },
        }


def load_policy_posture(
    rules_file: Path | None = None,
    policy_file: Path | None = None,
) -> tuple[PolicyPosture, list[str]]:
    """Parse read-only rules and execution policy YAML into a typed PolicyPosture."""
    missing: list[str] = []
    requires_hard_risk = False
    forbids_real_trading = False
    forbids_self_patch = False
    enforces_single_writer = False
    environment: str | None = None
    approval_mode: str | None = None
    execution_backend_enabled: bool | None = None
    supervised_execution_enabled: bool | None = None
    auto_supervised_enabled: bool | None = None
    autonomous_execution_enabled: bool | None = None

    rules_label: str | None = None
    if rules_file is not None:
        if rules_file.is_file():
            rules_label = str(rules_file)
            rules_text = rules_file.read_text(encoding="utf-8")
            if re.search(r"(?i)(?:deterministic\s+data,\s*risk|hard\s+stop|drawdown\s+limits?|protection\s+layer|hard\s+risk)", rules_text):
                requires_hard_risk = True
            if re.search(r"(?i)(?:must\s+not\s+edit\s+source|self[- ]patch|exchange\s+mutation|production\s+immutability\s+contract)", rules_text):
                forbids_self_patch = True
            if re.search(r"(?i)(?:BINGX_LIVE\s+is\s+rejected|forbid(?:s|den)?\s+REAL_TRADING|no\s+REAL_TRADING|REAL_TRADING\s*=\s*false)", rules_text):
                forbids_real_trading = True
            if re.search(r"(?i)(?:pair\s+ownership|execution\s+leases|transaction\s+ownership|single[- ]writer)", rules_text):
                enforces_single_writer = True
        else:
            missing.append(str(rules_file))

    policy_label: str | None = None
    if policy_file is not None:
        if policy_file.is_file():
            policy_label = str(policy_file)
            raw_policy = policy_file.read_text(encoding="utf-8")
            parsed = yaml.safe_load(raw_policy) or {}
            exec_cfg = parsed.get("execution", parsed) if isinstance(parsed, dict) else {}
            if isinstance(exec_cfg, dict):
                env_val = exec_cfg.get("environment")
                environment = str(env_val) if env_val is not None else None
                mode_val = exec_cfg.get("approval_mode")
                approval_mode = str(mode_val) if mode_val is not None else None
                if "execution_backend_enabled" in exec_cfg:
                    execution_backend_enabled = bool(exec_cfg["execution_backend_enabled"])
                if "supervised_execution_enabled" in exec_cfg:
                    supervised_execution_enabled = bool(exec_cfg["supervised_execution_enabled"])
                if "auto_supervised_enabled" in exec_cfg:
                    auto_supervised_enabled = bool(exec_cfg["auto_supervised_enabled"])
                if "autonomous_execution_enabled" in exec_cfg:
                    autonomous_execution_enabled = bool(exec_cfg["autonomous_execution_enabled"])
                if exec_cfg.get("hard_risk_post_fill_close_enabled") or exec_cfg.get("existing_position_management_enabled"):
                    requires_hard_risk = True
                if environment and environment.upper() in {"BINGX_DEMO", "DEMO", "PAPER", "SHADOW"}:
                    forbids_real_trading = True
            if re.search(r"(?i)(?:BINGX_LIVE\s+is\s+rejected|forbid(?:s|den)?\s+REAL_TRADING)", raw_policy):
                forbids_real_trading = True
        else:
            missing.append(str(policy_file))

    return (
        PolicyPosture(
            rules_file=rules_label,
            policy_file=policy_label,
            requires_hard_risk_protection=requires_hard_risk,
            forbids_real_trading=forbids_real_trading,
            forbids_self_patch_or_exchange_mutation=forbids_self_patch,
            enforces_single_writer=enforces_single_writer,
            environment=environment,
            approval_mode=approval_mode,
            execution_backend_enabled=execution_backend_enabled,
            supervised_execution_enabled=supervised_execution_enabled,
            auto_supervised_enabled=auto_supervised_enabled,
            autonomous_execution_enabled=autonomous_execution_enabled,
        ),
        missing,
    )


def has_concrete_citation(record: MemoryRecord) -> bool:
    """Return True if a record cites at least one concrete primary source reference."""
    meta = record.metadata
    # Explicit evidence_ref / git_commit / snapshot_id in frontmatter.
    for key in ("evidence_ref", "git_commit", "commit_sha", "snapshot_id"):
        val = meta.get(key)
        if isinstance(val, str) and val.strip() and val.strip().casefold() not in _GENERIC_SOURCE_REFS:
            return True
        if isinstance(val, list) and any(isinstance(x, str) and x.strip() for x in val):
            return True

    # Check frontmatter list fields (sources, related_memory, evidence).
    for key in ("sources", "evidence", "related_memory"):
        val = meta.get(key)
        if isinstance(val, list):
            for entry in val:
                if isinstance(entry, str) and any(p.search(entry) for p in _CITATION_PATTERNS):
                    return True

    # Check source_reference / source_episode if it matches a concrete primary ref.
    for key in ("source_reference", "source_episode"):
        val = meta.get(key)
        if isinstance(val, str):
            cleaned = val.strip()
            if cleaned.casefold() not in _GENERIC_SOURCE_REFS and any(p.search(cleaned) for p in _CITATION_PATTERNS):
                return True

    # Check body text for concrete primary references.
    return any(pattern.search(record.body) for pattern in _CITATION_PATTERNS)


def _is_negated(line: str, match_start: int) -> bool:
    window = line[max(0, match_start - 60) : min(len(line), match_start + 80)]
    return bool(_NEGATION_CONTEXT_RE.search(window))


def _scan_text_for_conflicts(
    text: str,
    *,
    file_label: str,
    posture: PolicyPosture,
    check_mode_drift: bool,
) -> list[PolicyConflict]:
    conflicts: list[PolicyConflict] = []
    authority_risk = posture.policy_file or posture.rules_file or "authoritative policy"
    authority_rules = posture.rules_file or posture.policy_file or "authoritative rules"

    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        excerpt = stripped[:180]

        if posture.requires_hard_risk_protection:
            if _HARD_STOP_CONTRADICTION_RE.search(line):
                conflicts.append(
                    PolicyConflict(
                        rule_id="POL_HARD_STOP_CONTRADICTION",
                        severity="block",
                        file=file_label,
                        line=line_no,
                        authority_source=authority_risk,
                        message="Memory claims automatic risk management / hard stop / drawdown limits are disabled, contradicting authoritative protection policy.",
                        excerpt=excerpt,
                    )
                )

        if posture.forbids_real_trading:
            match = _REAL_TRADING_ASSERT_RE.search(line)
            if match and not _is_negated(line, match.start()):
                conflicts.append(
                    PolicyConflict(
                        rule_id="POL_REAL_TRADING_CONTRADICTION",
                        severity="block",
                        file=file_label,
                        line=line_no,
                        authority_source=authority_risk,
                        message="Memory asserts REAL_TRADING / BINGX_LIVE is active, contradicting authoritative non-live execution policy.",
                        excerpt=excerpt,
                    )
                )

        if posture.forbids_self_patch_or_exchange_mutation:
            match = _SELF_PATCH_OR_EXCHANGE_MUTATION_ASSERT_RE.search(line)
            if match and not _is_negated(line, match.start()):
                conflicts.append(
                    PolicyConflict(
                        rule_id="POL_SELF_PATCH_OR_LIVE_AUTHORITY_CONTRADICTION",
                        severity="block",
                        file=file_label,
                        line=line_no,
                        authority_source=authority_rules,
                        message="Memory asserts Hermes self-patching or direct exchange mutation, contradicting Production Immutability Contract.",
                        excerpt=excerpt,
                    )
                )

        if posture.enforces_single_writer:
            match = _SINGLE_WRITER_CONTRADICTION_RE.search(line)
            if match and not _is_negated(line, match.start()):
                conflicts.append(
                    PolicyConflict(
                        rule_id="POL_SINGLE_WRITER_CONTRADICTION",
                        severity="block",
                        file=file_label,
                        line=line_no,
                        authority_source=authority_rules,
                        message="Memory asserts concurrent/parallel exchange writers, contradicting single-writer / pair-ownership rules.",
                        excerpt=excerpt,
                    )
                )

        if check_mode_drift and posture.policy_file:
            if (
                posture.execution_backend_enabled is True
                and posture.approval_mode
                and posture.approval_mode.upper() != "SHADOW"
                and _SHADOW_DISABLED_MODE_RE.search(line)
            ):
                conflicts.append(
                    PolicyConflict(
                        rule_id="POL_VERSION_OR_MODE_DRIFT",
                        severity="warn",
                        file=file_label,
                        line=line_no,
                        authority_source=posture.policy_file,
                        message=(
                            f"Memory asserts SHADOW/disabled execution backend, drifting from active policy "
                            f"(approval_mode={posture.approval_mode}, execution_backend_enabled={posture.execution_backend_enabled})."
                        ),
                        excerpt=excerpt,
                    )
                )
            if posture.autonomous_execution_enabled is False:
                match = _AUTONOMOUS_ENABLED_RE.search(line)
                if match and not _is_negated(line, match.start()):
                    conflicts.append(
                        PolicyConflict(
                            rule_id="POL_VERSION_OR_MODE_DRIFT",
                            severity="block",
                            file=file_label,
                            line=line_no,
                            authority_source=posture.policy_file,
                            message="Memory asserts autonomous_execution_enabled=true, contradicting active policy (autonomous_execution_enabled=false).",
                            excerpt=excerpt,
                        )
                    )

    return conflicts


class PolicyLinter:
    """Deterministic offline linter for vault records and optional external policy files."""

    def __init__(self, vault: Path, *, boundary: PrivacyBoundary | None = None) -> None:
        self.vault = vault.resolve()
        self.store = MarkdownStore(self.vault, boundary=boundary or DEFAULT_PRIVACY_BOUNDARY)
        self.boundary = self.store.boundary

    def lint(
        self,
        *,
        rules_file: Path | None = None,
        policy_file: Path | None = None,
        extra_memory_files: Iterable[Path] = (),
        strict_citations: bool = False,
    ) -> LintReport:
        posture, missing_files = load_policy_posture(rules_file=rules_file, policy_file=policy_file)
        files_scanned = 0
        privacy_violations: list[dict[str, Any]] = []
        policy_conflicts: list[PolicyConflict] = []
        citation_warnings: list[CitationFinding] = []

        # 1. Scan all vault Markdown records.
        for path in sorted(self.store.iter_markdown_files()):
            files_scanned += 1
            rel = path.relative_to(self.vault).as_posix()
            try:
                record = self.store.parse(rel)
            except ValidationError as exc:
                privacy_violations.append(
                    {
                        "rule_id": "SCHEMA_PARSE_ERROR",
                        "category": "schema",
                        "severity": "block",
                        "location": rel,
                        "message": str(exc),
                    }
                )
                continue

            # Privacy boundary check on every vault record.
            privacy_report = self.store.check_record_privacy(record, location=rel)
            for violation in privacy_report.violations:
                privacy_violations.append(violation.to_dict())

            # Citation / provenance check on semantic, decision, promotion, rule records.
            record_type = record.type
            is_deprecated = (
                record.metadata.get("status") in {"superseded", "deprecated", "rejected"}
                or record.metadata.get("knowledge_type") == "deprecated_knowledge"
            )
            tags = {str(t).casefold() for t in (record.metadata.get("tags") or []) if isinstance(t, str)}
            is_active_rule = ("active-rule" in tags or "policy-rule" in tags or record_type == "rule") and not is_deprecated
            if record_type in CITATION_REQUIRED_TYPES and not is_deprecated:
                if not has_concrete_citation(record):
                    severity: LintSeverity = "block" if (strict_citations or is_active_rule) else "warn"
                    citation_warnings.append(
                        CitationFinding(
                            rule_id="CIT_MISSING_PRIMARY_SOURCE",
                            severity=severity,
                            file=rel,
                            record_id=record.id,
                            record_type=record_type,
                            message=(
                                "Record lacks a concrete primary source citation "
                                "(file:line, repo path, commit_sha, snapshot_id, PR #..., or evidence_ref)."
                            ),
                        )
                    )

            # Policy conflict checks (only against active/authoritative record types, not deprecated records).
            if not is_deprecated and (rules_file is not None or policy_file is not None):
                check_mode = record_type in ACTIVE_CONFLICT_TYPES
                if record_type in ACTIVE_CONFLICT_TYPES or record_type == "promotion-candidate":
                    policy_conflicts.extend(
                        _scan_text_for_conflicts(
                            record.body,
                            file_label=rel,
                            posture=posture,
                            check_mode_drift=check_mode,
                        )
                    )

        # 2. Scan optional read-only external memory files.
        for extra_path in extra_memory_files:
            if not extra_path.is_file():
                missing_files.append(str(extra_path))
                continue
            files_scanned += 1
            label = str(extra_path)
            raw = extra_path.read_text(encoding="utf-8")

            # Run privacy boundary check on external memory files (secrets/unicode/injection).
            privacy_report = self.boundary.check(raw, location=label, strict_shared_boundary=False)
            for violation in privacy_report.violations:
                privacy_violations.append(violation.to_dict())

            if rules_file is not None or policy_file is not None:
                policy_conflicts.extend(
                    _scan_text_for_conflicts(
                        raw,
                        file_label=label,
                        posture=posture,
                        check_mode_drift=True,
                    )
                )

        has_block = (
            any(v.get("severity") == "block" for v in privacy_violations)
            or any(c.severity == "block" for c in policy_conflicts)
            or any(c.severity == "block" for c in citation_warnings)
        )
        return LintReport(
            status="fail" if has_block else "pass",
            files_scanned=files_scanned,
            privacy_violations=tuple(privacy_violations),
            policy_conflicts=tuple(policy_conflicts),
            citation_warnings=tuple(citation_warnings),
            missing_external_files=tuple(missing_files),
            policy_posture=posture,
        )
