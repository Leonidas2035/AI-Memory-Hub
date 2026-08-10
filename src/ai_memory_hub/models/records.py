from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from decimal import Decimal

ALLOWED_TYPES = {"short-term", "episodic", "semantic", "decision", "task", "project-state", "research", "entity", "promotion-candidate"}
KNOWLEDGE_TYPES = {"verified_fact", "decision", "assumption", "hypothesis", "inference", "deprecated_knowledge"}
TASK_STATUSES = {"backlog", "ready", "active", "blocked", "review", "done", "cancelled"}


class ValidationError(ValueError):
    pass


def now_date() -> str:
    return date.today().isoformat()


def validate_metadata(metadata: dict[str, Any], expected_type: str | None = None) -> None:
    record_type = metadata.get("type")
    if record_type not in ALLOWED_TYPES:
        raise ValidationError(f"unknown or missing type: {record_type!r}")
    if expected_type and record_type != expected_type:
        raise ValidationError(f"expected type {expected_type!r}, got {record_type!r}")
    for key in ("id", "created", "updated"):
        if not metadata.get(key):
            raise ValidationError(f"missing required field: {key}")
    if record_type != "short-term":
        for key in ("source_type", "source_agent", "source_reference", "author", "confidence", "verification_status"):
            if key not in metadata:
                raise ValidationError(f"missing provenance field: {key}")
    confidence = metadata.get("confidence")
    if confidence is not None and not isinstance(confidence, (int, float)):
        raise ValidationError("confidence must be numeric")
    if record_type == "semantic" and metadata.get("knowledge_type") not in KNOWLEDGE_TYPES:
        raise ValidationError("semantic notes require a valid knowledge_type")
    if record_type == "task" and metadata.get("status") not in TASK_STATUSES:
        raise ValidationError("tasks require a valid status")


@dataclass
class MemoryRecord:
    metadata: dict[str, Any]
    title: str
    body: str
    path: str | None = None

    @property
    def id(self) -> str:
        return str(self.metadata["id"])

    @property
    def type(self) -> str:
        return str(self.metadata["type"])

    @classmethod
    def create(cls, metadata: dict[str, Any], title: str, body: str) -> "MemoryRecord":
        metadata = dict(metadata)
        today = now_date()
        metadata.setdefault("created", today)
        metadata.setdefault("updated", today)
        validate_metadata(metadata)
        return cls(metadata, title, body)


@dataclass(frozen=True)
class SearchResult:
    id: str
    path: str
    title: str
    type: str
    score: float
    snippet: str
    updated: str
    provenance: dict[str, Any] = field(default_factory=dict)


@dataclass
class CodexWorkSession:
    """Observable work only; this deliberately has no reasoning/CoT field."""
    session_id: str
    project: str
    objective: str
    agent: str = "codex"
    external_session_reference: str | None = None
    model: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    started_at: str = ""
    completed_at: str | None = None
    status: str = "active"
    events: list[dict[str, Any]] = field(default_factory=list)
    files_examined: list[str] = field(default_factory=list)
    files_modified: list[str] = field(default_factory=list)
    commands_executed: list[dict[str, Any]] = field(default_factory=list)
    tests_executed: list[dict[str, Any]] = field(default_factory=list)
    test_results: list[dict[str, Any]] = field(default_factory=list)
    decisions_made: list[str] = field(default_factory=list)
    errors_encountered: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    tasks_created: list[str] = field(default_factory=list)
    tasks_completed: list[str] = field(default_factory=list)
    resulting_commits: list[str] = field(default_factory=list)
    resulting_branch: str | None = None
    remote_push_status: list[str] = field(default_factory=list)
    unresolved_questions: list[str] = field(default_factory=list)
    next_recommended_actions: list[str] = field(default_factory=list)


@dataclass
class PromotionCandidate:
    candidate_id: str
    source_episode: str
    statement: str
    knowledge_type: str
    confidence: float
    verification_status: str
    evidence: list[str] = field(default_factory=list)
    projects: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    status: str = "pending"
    conflicts_with: list[str] = field(default_factory=list)


@dataclass
class ProjectStateDelta:
    implemented_add: list[str] = field(default_factory=list)
    implemented_remove: list[str] = field(default_factory=list)
    in_progress_add: list[str] = field(default_factory=list)
    known_issues_add: list[str] = field(default_factory=list)
    known_issues_resolve: list[str] = field(default_factory=list)
    blockers_add: list[str] = field(default_factory=list)
    blockers_resolve: list[str] = field(default_factory=list)
    decisions_add: list[str] = field(default_factory=list)
    latest_verification: list[str] = field(default_factory=list)
    next_actions: list[str] = field(default_factory=list)
    last_verified: str | None = None


@dataclass(frozen=True)
class IndicatorRequest:
    name: str
    parameters: tuple[float, ...] = ()
    pane: str = "main"


@dataclass(frozen=True)
class IndicatorObservation:
    name: str
    values: dict[str, Any] = field(default_factory=dict)
    parameters: tuple[float, ...] = ()
    pane: str = "main"


@dataclass(frozen=True)
class MarketSourceReference:
    provider: str
    tool: str | None
    request_parameters: dict[str, Any]
    requested_at: str
    response_status: str
    source_mode: str = "external_result"


@dataclass(frozen=True)
class MarketAnalysisRequest:
    symbol: str
    market: str
    interval: str
    indicators: tuple[IndicatorRequest, ...] = ()
    requested_at: str = ""
    purpose: str = "market research"
    project: str | None = None
    research_session: str | None = None


@dataclass
class MarketObservation:
    observation_id: str
    provider: str
    symbol: str
    market_type: str
    timeframe: str
    observed_at: str | None
    received_at: str
    price_context: dict[str, Any] = field(default_factory=dict)
    indicators: list[IndicatorObservation] = field(default_factory=list)
    source_reference: MarketSourceReference | None = None
    status: str = "AVAILABLE"
    confidence: float = 0.0
    raw_payload_reference: str | None = None
    notes: str | None = None


@dataclass
class MarketResearchRecord:
    research_id: str
    observation_id: str
    project: str
    status: str = "OBSERVATION"
    interpretation: str | None = None
    hypothesis: str | None = None


@dataclass
class TradingHypothesis:
    hypothesis_id: str
    research_id: str
    statement: str
    symbol: str
    market: str
    timeframe: str
    direction: str = "NONE"
    conditions: list[str] = field(default_factory=list)
    invalidation_conditions: list[str] = field(default_factory=list)
    confidence: float = 0.0
    status: str = "HYPOTHESIS"
    evidence: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class BacktestEvidence:
    evidence_id: str
    hypothesis_id: str
    evidence_type: str
    status: str
    reference: str


@dataclass(frozen=True)
class Candle:
    symbol: str; market: str; interval: str; open_time: int; close_time: int
    open: Decimal; high: Decimal; low: Decimal; close: Decimal; volume: Decimal
    quote_volume: Decimal | None = None; trade_count: int | None = None
    taker_buy_base_volume: Decimal | None = None; taker_buy_quote_volume: Decimal | None = None
    provider: str = "Binance"; received_at: str = ""


@dataclass(frozen=True)
class CandleBatch:
    provider: str; symbol: str; market: str; interval: str; start_time: int | None; end_time: int | None
    candles: tuple[Candle, ...]; source_reference: dict[str, Any]; request_id: str; received_at: str


@dataclass(frozen=True)
class FeatureDefinition:
    name: str; version: str; parameters: dict[str, Any]; input_requirements: str; warmup_period: int; implementation_reference: str


@dataclass(frozen=True)
class FeatureSet:
    feature_set_id: str; dataset_id: str; features: tuple[FeatureDefinition, ...]; generated_at: str; code_version: str; parameters_hash: str


@dataclass(frozen=True)
class MarketDatasetManifest:
    dataset_id: str; provider: str; symbol: str; market: str; interval: str; start_time: int; end_time: int
    candle_count: int; gap_count: int; storage_path: str; validation_status: str
