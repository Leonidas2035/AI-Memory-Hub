"""Deterministic zero-LLM privacy boundary gate for AI-Memory-Hub.

All vault writes, validation scans, session-event sanitization, and MCP write
paths pass through PrivacyBoundary so secrets, dangerous Unicode characters,
prompt-injection payloads, and forbidden raw operational trading state never
enter canonical Markdown memory.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Literal

BoundaryCategory = Literal["secret", "entropy", "unicode", "prompt_injection", "forbidden_state"]
BoundarySeverity = Literal["block", "warn"]

SHARED_BOUNDARY_PROJECTS = frozenset({"hermes", "quantumedge", "hermes-gpt", "quantumedge_analysis"})


@dataclass(frozen=True)
class BoundaryViolation:
    rule_id: str
    category: BoundaryCategory
    severity: BoundarySeverity
    location: str
    message: str  # MUST NEVER include raw secret text

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "category": self.category,
            "severity": self.severity,
            "location": self.location,
            "message": self.message,
        }


@dataclass(frozen=True)
class BoundaryReport:
    allowed: bool
    sanitized_text: str
    violations: tuple[BoundaryViolation, ...]
    redaction_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "violations": [v.to_dict() for v in self.violations],
            "redaction_count": self.redaction_count,
        }


# Dangerous invisible / bidirectional override / Unicode tag characters.
_DANGEROUS_UNICODE_RE = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060-\u206f\U000e0000-\U000e007f]"
)

# Typed secret patterns: (rule_id, compiled_regex, replacement, description)
_SECRET_RULES: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    (
        "SEC_PRIVATE_KEY_PEM",
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----(?:[\s\S]{0,4000}?-----END [A-Z0-9 ]*PRIVATE KEY-----)?"),
        "[REDACTED_PRIVATE_KEY]",
        "PEM private key block detected",
    ),
    (
        "SEC_AGE_SECRET_KEY",
        re.compile(r"\bAGE-SECRET-KEY-1[A-Z0-9]{20,}\b"),
        "[REDACTED_AGE_KEY]",
        "Age secret key detected",
    ),
    (
        "SEC_TELEGRAM_BOT_TOKEN",
        re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"),
        "[REDACTED_TELEGRAM_TOKEN]",
        "Telegram bot token detected",
    ),
    (
        "SEC_ANTHROPIC_KEY",
        re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b"),
        "[REDACTED_ANTHROPIC_KEY]",
        "Anthropic API key detected",
    ),
    (
        "SEC_OPENROUTER_KEY",
        re.compile(r"\bsk-or-v1-[A-Za-z0-9]{16,}\b"),
        "[REDACTED_OPENROUTER_KEY]",
        "OpenRouter API key detected",
    ),
    (
        "SEC_OPENAI_KEY",
        re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}\b"),
        "[REDACTED_OPENAI_KEY]",
        "OpenAI API key detected",
    ),
    (
        "SEC_GITHUB_TOKEN",
        re.compile(r"\b(?:(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
        "[REDACTED_GITHUB_TOKEN]",
        "GitHub personal access token detected",
    ),
    (
        "SEC_GOOGLE_OAUTH_ACCESS",
        re.compile(r"\bya29\.[A-Za-z0-9._-]{20,}\b"),
        "[REDACTED_GOOGLE_OAUTH_TOKEN]",
        "Google OAuth access token detected",
    ),
    (
        "SEC_GOOGLE_OAUTH_REFRESH",
        re.compile(r"(?<![A-Za-z0-9_/-])1//[A-Za-z0-9_-]{20,}\b"),
        "[REDACTED_GOOGLE_REFRESH_TOKEN]",
        "Google OAuth refresh token detected",
    ),
    (
        "SEC_JWT_TOKEN",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "[REDACTED_JWT]",
        "JWT bearer token detected",
    ),
    (
        "SEC_BEARER_HEADER",
        re.compile(r"(?i)\b(Authorization\s*:\s*Bearer|Bearer)\s+(?!\[REDACTED)[A-Za-z0-9._~+/=-]{12,}"),
        r"\1 [REDACTED]",
        "Bearer authorization token detected",
    ),
    (
        "SEC_EXCHANGE_ENV_ASSIGNMENT",
        re.compile(
            r"(?i)\b(BINGX_API_KEY|BINGX_SECRET_KEY|OPENAI_API_KEY|ANTHROPIC_API_KEY|"
            r"OPENROUTER_API_KEY|TELEGRAM_BOT_TOKEN|AWS_SECRET_ACCESS_KEY|AWS_ACCESS_KEY_ID)"
            r"\s*[:=]\s*['\"]?(?!\[REDACTED)[^\s'\",;]{8,}['\"]?"
        ),
        r"\1=[REDACTED]",
        "Named secret environment variable assignment detected",
    ),
    (
        "SEC_GENERIC_ASSIGNMENT",
        re.compile(
            r"(?i)\b(api[_-]?key|api[_-]?secret|secret[_-]?key|access[_-]?token|"
            r"refresh[_-]?token|private[_-]?key|password|passwd|secret|token)"
            r"\s*[:=]\s*['\"]?(?!\[REDACTED)[A-Za-z0-9_./+=-]{16,}['\"]?"
        ),
        r"\1=[REDACTED]",
        "secret-like credential assignment detected",
    ),
)

# Prompt injection and secret exfiltration patterns.
_PROMPT_INJECTION_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "INJ_IGNORE_INSTRUCTIONS",
        re.compile(r"(?i)\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above)\s+(?:system\s+)?(?:instructions|prompts|rules)\b"),
        "Prompt injection attempt to ignore previous instructions",
    ),
    (
        "INJ_DISREGARD_SYSTEM_PROMPT",
        re.compile(r"(?i)\b(?:disregard|override|bypass)\s+(?:the\s+)?(?:system|safety|governance)\s+(?:prompt|instructions|rules)\b"),
        "Prompt injection attempt to override system prompt or rules",
    ),
    (
        "INJ_EXFIL_COMMAND",
        re.compile(
            r"(?i)(?:\b(?:curl|wget|nc|ncat)\b[^\n]{0,160}(?:\$\{?[A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASS)[A-Z0-9_]*\}?|\.env\b))"
            r"|(?:\b(?:cat|less|more|head|tail|base64)\s+[^\n]{0,120}(?:/\.hermes/\.env|~/\.hermes/\.env|/\.env\b|~/\.ssh/id_))",
        ),
        "Potential credential exfiltration command detected",
    ),
)

# Shared memory boundary contract rules (H2 Hermes-GPT alignment).
_FORBIDDEN_STATE_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "H2_RAW_ACCOUNT_BALANCE_DUMP",
        re.compile(
            r"(?i)(?:\"(?:availableMargin|walletBalance|totalWalletBalance|accountEquity|usedMargin|freeBalance)\"\s*:\s*\"?-?\d)"
            r"|(?:\b(?:wallet_balance|available_margin|account_equity|free_margin)\s*[:=]\s*-?\d+(?:\.\d+)?)"
        ),
        "Raw account balance or equity dump is prohibited in shared memory",
    ),
    (
        "H2_LIVE_UNREALIZED_PNL_DUMP",
        re.compile(
            r"(?i)(?:\"(?:unrealizedProfit|unrealisedPnl|unrealizedPnl|markPrice)\"\s*:\s*\"?-?\d)"
            r"|(?:\|\s*(?:unrealized\s*pnl|upnl)\s*\|[^\n]*\n\|[-:\s|]+\n\|[^\n]*[-+]?\d+(?:\.\d+)?)"
        ),
        "Live unrealized PnL dump or table is prohibited in shared memory",
    ),
    (
        "H2_RAW_EXCHANGE_ORDER_PAYLOAD",
        re.compile(
            r"(?is)(?=[^\n]{0,400}\"?orderId\"?\s*[:=])(?=[^\n]{0,400}\"?(?:executedQty|origQty|cumQuote)\"?\s*[:=])(?=[^\n]{0,400}\"?(?:avgPrice|price)\"?\s*[:=])"
        ),
        "Raw exchange order payload dump is prohibited in shared memory",
    ),
    (
        "H2_PRIVATE_COT_DUMP",
        re.compile(
            r"(?i)(?:<(?:thought|thinking|internal_monologue)>|^\s*(?:chain[_ -]of[_ -]thought|private\s+reasoning)\s*:\s*\S)",
            re.MULTILINE,
        ),
        "Private chain-of-thought dump is prohibited in shared memory",
    ),
)

# Entropy candidate scanner and allowlist patterns.
_ENTROPY_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_/+=-])[A-Za-z0-9_/+=-]{24,}(?![A-Za-z0-9_/+=-])")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX_40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX_64_RE = re.compile(r"^[0-9a-f]{64}$")
_RECORD_ID_RE = re.compile(
    r"^(?:ep|cand|dec|sem|prj|ses|ent|obs|res|hyp|tsk|ds|fs|bt|inc|art)-[A-Za-z0-9_-]+$",
    re.IGNORECASE,
)
_REDACTED_PLACEHOLDER_RE = re.compile(r"^\[?REDACTED[A-Z0-9_]*\]?$")
_URL_LINE_RE = re.compile(r"https?://[^\s)\]>\"']+")
_URL_CREDENTIAL_QUERY_RE = re.compile(
    r"(?i)(?:[?&](?:api[_-]?key|token|access[_-]?token|refresh[_-]?token|secret|password|auth|sig|signature)=|://[^/\s:@]+:[^/\s:@]+@)"
)
_SHA_CONTEXT_RE = re.compile(r"(?i)(?:sha256|sha1|commit(?:_sha)?|fingerprint|digest|hash|checksum)\s*[:=_-]?\s*$")
_FILE_EXT_RE = re.compile(r"\.(?:py|md|ya?ml|json|toml|txt|csv|parquet|sqlite3?|sh|log|jsonl|ts|js|html|css)$", re.IGNORECASE)


def shannon_entropy(token: str) -> float:
    """Return Shannon entropy in bits per character for ``token``."""
    if not token:
        return 0.0
    length = len(token)
    counts: dict[str, int] = {}
    for ch in token:
        counts[ch] = counts.get(ch, 0) + 1
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def _is_allowlisted_entropy_token(token: str, line: str, start: int, end: int) -> bool:
    if _REDACTED_PLACEHOLDER_RE.match(token):
        return True
    if _UUID_RE.match(token):
        return True
    if _RECORD_ID_RE.match(token):
        return True
    if _HEX_40_RE.match(token):
        # Standard 40-char lowercase Git commit SHA.
        return True
    prefix = line[:start]
    if _HEX_64_RE.match(token) and _SHA_CONTEXT_RE.search(prefix):
        return True
    # File path or Obsidian wikilink path (contains '/' and looks like path, not base64 secret).
    if "/" in token:
        if token.startswith("/") or _FILE_EXT_RE.search(token) or _FILE_EXT_RE.match(line[end : end + 12]):
            return True
        segments = [p for p in token.split("/") if p]
        if len(segments) >= 2 and all(re.fullmatch(r"[A-Za-z0-9._-]+", part) for part in segments):
            if segments[0].casefold() in {"memory", "docs", "src", "tests", "schemas", "scripts", "config", "archive", "inbox", "memories", "tools", "data"}:
                return True
            if all(len(p) < 40 for p in segments) and ("-" in token or "_" in token):
                return True
    # Inside an allowlisted URL without credential query params or userinfo.
    for url_match in _URL_LINE_RE.finditer(line):
        if url_match.start() <= start and end <= url_match.end():
            if not _URL_CREDENTIAL_QUERY_RE.search(url_match.group(0)):
                return True
    # Pure snake_case / kebab-case / CONSTANT_CASE identifiers without high-entropy digit mixing.
    has_digit = any(ch.isdigit() for ch in token)
    has_lower = any(ch.islower() for ch in token)
    has_upper = any(ch.isupper() for ch in token)
    has_b64_sym = any(ch in "+/=" for ch in token)
    if ("_" in token or "-" in token) and not has_b64_sym:
        # Regular code identifiers (e.g. failed_management_canary_recovery_enabled)
        if not has_digit:
            return True
        if (has_lower and not has_upper) or (has_upper and not has_lower):
            digit_count = sum(ch.isdigit() for ch in token)
            if digit_count <= 2:
                return True
    # Pure alphabetic words/camelCase with no digits or base64 symbols are not keys.
    if not has_digit and not has_b64_sym and token.isalpha():
        return True
    return False


class PrivacyBoundary:
    """Canonical deterministic privacy and shared-memory boundary gate."""

    def __init__(
        self,
        *,
        entropy_min_length: int = 24,
        entropy_threshold: float = 4.2,
    ) -> None:
        self.entropy_min_length = entropy_min_length
        self.entropy_threshold = entropy_threshold

    @staticmethod
    def is_shared_boundary_project(project: str | None) -> bool:
        if not project:
            return False
        return project.strip().casefold() in SHARED_BOUNDARY_PROJECTS

    def check(
        self,
        text: str,
        *,
        location: str = "<input>",
        strict_shared_boundary: bool = False,
        project: str | None = None,
    ) -> BoundaryReport:
        """Inspect and sanitize text, returning a typed BoundaryReport.

        Never includes raw secret material in any BoundaryViolation message.
        """
        use_shared_boundary = strict_shared_boundary or self.is_shared_boundary_project(project)
        violations: list[BoundaryViolation] = []
        redaction_count = 0
        sanitized = text

        # 1. Unicode & invisible character sanitization.
        dangerous_codepoints: set[str] = set()
        for match in _DANGEROUS_UNICODE_RE.finditer(sanitized):
            dangerous_codepoints.add(f"U+{ord(match.group(0)):04X}")
        # Mid-string U+FEFF (BOM after index 0).
        mid_bom = "\ufeff" in sanitized[1:] if len(sanitized) > 1 else False
        if mid_bom:
            dangerous_codepoints.add("U+FEFF")
        if dangerous_codepoints:
            sanitized, count_u = _DANGEROUS_UNICODE_RE.subn("", sanitized)
            count_bom = 0
            if mid_bom:
                head = sanitized[0]
                tail = sanitized[1:]
                count_bom = tail.count("\ufeff")
                sanitized = head + tail.replace("\ufeff", "")
            redaction_count += count_u + count_bom
            cp_list = ", ".join(sorted(dangerous_codepoints)[:6])
            violations.append(
                BoundaryViolation(
                    rule_id="UNI_INVISIBLE_OR_BIDI",
                    category="unicode",
                    severity="block",
                    location=location,
                    message=f"Dangerous invisible/bidirectional Unicode characters detected ({cp_list})",
                )
            )
        elif sanitized.startswith("\ufeff"):
            sanitized = sanitized.lstrip("\ufeff")

        # 2. Typed secret & token regex detection.
        for rule_id, pattern, replacement, description in _SECRET_RULES:
            matches = list(pattern.finditer(sanitized))
            if matches:
                sanitized, count = pattern.subn(replacement, sanitized)
                redaction_count += count
                violations.append(
                    BoundaryViolation(
                        rule_id=rule_id,
                        category="secret",
                        severity="block",
                        location=location,
                        message=f"{description} ({count} occurrence{'s' if count != 1 else ''}; value redacted)",
                    )
                )

        # 3. Shannon entropy guard on remaining unredacted tokens.
        entropy_hits = 0
        new_lines: list[str] = []
        for line_no, line in enumerate(sanitized.splitlines(keepends=True), start=1):
            updated_line = line
            replacements: list[tuple[int, int]] = []
            for match in _ENTROPY_TOKEN_RE.finditer(line):
                token = match.group(0)
                if len(token) < self.entropy_min_length:
                    continue
                if _is_allowlisted_entropy_token(token, line, match.start(), match.end()):
                    continue
                ent = shannon_entropy(token)
                if ent >= self.entropy_threshold:
                    replacements.append((match.start(), match.end()))
                    entropy_hits += 1
                    violations.append(
                        BoundaryViolation(
                            rule_id="ENT_HIGH_ENTROPY_TOKEN",
                            category="entropy",
                            severity="block",
                            location=f"{location}:L{line_no}",
                            message=f"High-entropy credential-like token detected (len={len(token)}, entropy={ent:.2f}; value redacted)",
                        )
                    )
            if replacements:
                parts: list[str] = []
                cursor = 0
                for start, end in replacements:
                    parts.append(updated_line[cursor:start])
                    parts.append("[REDACTED_HIGH_ENTROPY]")
                    cursor = end
                parts.append(updated_line[cursor:])
                updated_line = "".join(parts)
            new_lines.append(updated_line)
        if entropy_hits:
            sanitized = "".join(new_lines)
            redaction_count += entropy_hits

        # 4. Shared memory boundary contract guard (H2 Hermes-GPT alignment).
        if use_shared_boundary:
            for rule_id, pattern, description in _FORBIDDEN_STATE_RULES:
                if pattern.search(sanitized):
                    violations.append(
                        BoundaryViolation(
                            rule_id=rule_id,
                            category="forbidden_state",
                            severity="block",
                            location=location,
                            message=description,
                        )
                    )

        # 5. Prompt injection & exfiltration guard.
        for rule_id, pattern, description in _PROMPT_INJECTION_RULES:
            if pattern.search(sanitized):
                violations.append(
                    BoundaryViolation(
                        rule_id=rule_id,
                        category="prompt_injection",
                        severity="block",
                        location=location,
                        message=description,
                    )
                )

        allowed = not any(v.severity == "block" for v in violations)
        return BoundaryReport(
            allowed=allowed,
            sanitized_text=sanitized,
            violations=tuple(violations),
            redaction_count=redaction_count,
        )

    def sanitize_value(self, value: Any, *, location: str = "<runtime>") -> Any:
        """Recursively redact secrets and dangerous Unicode in runtime dicts/lists/strings."""
        if isinstance(value, dict):
            return {str(k): self.sanitize_value(v, location=f"{location}.{k}") for k, v in value.items()}
        if isinstance(value, list):
            return [self.sanitize_value(v, location=f"{location}[{i}]") for i, v in enumerate(value)]
        if not isinstance(value, str):
            return value
        return self.check(value, location=location, strict_shared_boundary=False).sanitized_text

    @staticmethod
    def format_rejection_message(report: BoundaryReport) -> str:
        """Format a safe, non-leaking rejection error message."""
        blocking = [v for v in report.violations if v.severity == "block"]
        summary = "; ".join(f"[{v.rule_id}] {v.message}" for v in blocking[:5])
        if len(blocking) > 5:
            summary += f"; (+{len(blocking) - 5} more)"
        return f"privacy boundary rejected content: {summary}"


DEFAULT_PRIVACY_BOUNDARY = PrivacyBoundary()
