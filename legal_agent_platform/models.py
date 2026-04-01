from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

ReviewStatus = Literal["risk", "pass", "na", "needs_review"]
TaskState = Literal[
    "initialized",
    "contract_parsed",
    "rules_loaded",
    "reviewing",
    "report_ready",
    "evaluated",
    "completed",
    "failed",
]

DISPLAY_TZ = ZoneInfo("Asia/Shanghai")
DISPLAY_TZ_LABEL = "北京时间"


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def format_display_time(value: str) -> str:
    if not value:
        return ""
    try:
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    localized = parsed.astimezone(DISPLAY_TZ)
    return localized.strftime(f"%Y-%m-%d %H:%M:%S {DISPLAY_TZ_LABEL}")


def to_dict(value: Any) -> Any:
    if is_dataclass(value):
        return {k: to_dict(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {k: to_dict(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_dict(item) for item in value]
    return value


@dataclass(slots=True)
class RuleTemplate:
    id: str
    sequence: int
    title: str
    severity: str
    keywords: list[str]
    review_requirement: str
    review_note: str
    draft_clause: str = ""
    alternative_clause_1: str = ""
    alternative_clause_2: str = ""
    followup_1: str = ""
    followup_2: str = ""
    applicable_contract_types: list[str] = field(default_factory=list)
    decision_policy: str = "contextual"
    must_include_any: list[str] = field(default_factory=list)
    must_exclude_any: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RuleTemplate":
        return cls(
            id=data["id"],
            sequence=data["sequence"],
            title=data["title"],
            severity=data["severity"],
            keywords=list(data.get("keywords", [])),
            review_requirement=data.get("review_requirement", ""),
            review_note=data.get("review_note", ""),
            draft_clause=data.get("draft_clause", ""),
            alternative_clause_1=data.get("alternative_clause_1", ""),
            alternative_clause_2=data.get("alternative_clause_2", ""),
            followup_1=data.get("followup_1", ""),
            followup_2=data.get("followup_2", ""),
            applicable_contract_types=list(data.get("applicable_contract_types", [])),
            decision_policy=data.get("decision_policy", "contextual"),
            must_include_any=list(data.get("must_include_any", [])),
            must_exclude_any=list(data.get("must_exclude_any", [])),
        )


@dataclass(slots=True)
class RulePack:
    id: str
    name: str
    version: str
    source: str
    description: str
    rules: list[RuleTemplate]
    scope: str = "builtin"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RulePack":
        return cls(
            id=data["id"],
            name=data["name"],
            version=data["version"],
            source=data["source"],
            description=data["description"],
            rules=[RuleTemplate.from_dict(item) for item in data["rules"]],
            scope=data.get("scope", "builtin"),
        )


@dataclass(slots=True)
class ContractParagraph:
    index: int
    text: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContractParagraph":
        return cls(**data)


@dataclass(slots=True)
class ContractDocument:
    id: str
    name: str
    filename: str
    source_type: str
    contract_type: str
    paragraphs: list[ContractParagraph]
    raw_text: str

    def paragraph(self, index: int) -> ContractParagraph | None:
        for paragraph in self.paragraphs:
            if paragraph.index == index:
                return paragraph
        return None

    def find_paragraphs(
        self,
        keywords: list[str],
        *,
        require_all: bool = False,
    ) -> list[ContractParagraph]:
        matches: list[ContractParagraph] = []
        for paragraph in self.paragraphs:
            text = paragraph.text
            has_match = all(term in text for term in keywords) if require_all else any(
                term in text for term in keywords
            )
            if has_match:
                matches.append(paragraph)
        return matches

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContractDocument":
        return cls(
            id=data["id"],
            name=data["name"],
            filename=data["filename"],
            source_type=data["source_type"],
            contract_type=data["contract_type"],
            raw_text=data["raw_text"],
            paragraphs=[ContractParagraph.from_dict(item) for item in data["paragraphs"]],
        )


@dataclass(slots=True)
class GoldStandardRule:
    rule_id: int
    title: str
    expected_status: str
    severity: str
    evidence_text: str
    evidence_refs: list[int]
    note: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GoldStandardRule":
        return cls(**data)


@dataclass(slots=True)
class GoldStandard:
    id: str
    name: str
    source: str
    contract_name: str
    rules: list[GoldStandardRule]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GoldStandard":
        return cls(
            id=data["id"],
            name=data["name"],
            source=data["source"],
            contract_name=data["contract_name"],
            rules=[GoldStandardRule.from_dict(item) for item in data["rules"]],
        )


@dataclass(slots=True)
class EvidenceItem:
    paragraph_index: int
    text: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvidenceItem":
        return cls(**data)


@dataclass(slots=True)
class AuditEvent:
    timestamp: str
    state: TaskState
    step: str
    message: str
    payload: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AuditEvent":
        return cls(**data)


@dataclass(slots=True)
class ReviewFinding:
    rule_id: str
    sequence: int
    title: str
    status: ReviewStatus
    severity: str
    summary: str
    rationale: str
    evidence: list[EvidenceItem]
    suggested_revision: str
    followup: str
    confidence: float
    tool_trace: list[str]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReviewFinding":
        return cls(
            rule_id=data["rule_id"],
            sequence=data["sequence"],
            title=data["title"],
            status=data["status"],
            severity=data["severity"],
            summary=data["summary"],
            rationale=data["rationale"],
            evidence=[EvidenceItem.from_dict(item) for item in data["evidence"]],
            suggested_revision=data["suggested_revision"],
            followup=data["followup"],
            confidence=data["confidence"],
            tool_trace=list(data["tool_trace"]),
        )


@dataclass(slots=True)
class ReviewMetrics:
    risk_count: int
    pass_count: int
    na_count: int
    needs_review_count: int

    @classmethod
    def from_findings(cls, findings: list[ReviewFinding]) -> "ReviewMetrics":
        return cls(
            risk_count=sum(item.status == "risk" for item in findings),
            pass_count=sum(item.status == "pass" for item in findings),
            na_count=sum(item.status == "na" for item in findings),
            needs_review_count=sum(item.status == "needs_review" for item in findings),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReviewMetrics":
        return cls(**data)


@dataclass(slots=True)
class ReportDigest:
    executive_summary: str
    risk_overview: list[str]
    next_actions: list[str]
    reviewer_flags: list[str]
    generated_by: str
    model_name: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReportDigest":
        return cls(
            executive_summary=data.get("executive_summary", ""),
            risk_overview=list(data.get("risk_overview", [])),
            next_actions=list(data.get("next_actions", [])),
            reviewer_flags=list(data.get("reviewer_flags", [])),
            generated_by=data.get("generated_by", ""),
            model_name=data.get("model_name", ""),
        )


@dataclass(slots=True)
class RuleScore:
    rule_id: int
    title: str
    expected_status: str
    actual_status: str
    hit_score: int
    accuracy_score: int
    evidence_score: int
    suggestion_score: int
    usability_score: int
    notes: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RuleScore":
        return cls(**data)


@dataclass(slots=True)
class ReviewScorecard:
    weighted_total: float
    weighted_breakdown: dict[str, float]
    precision: float
    recall: float
    f1: float
    false_positive_count: int
    false_negative_count: int
    critical_miss_count: int
    rule_scores: list[RuleScore]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReviewScorecard":
        return cls(
            weighted_total=data["weighted_total"],
            weighted_breakdown=dict(data["weighted_breakdown"]),
            precision=data["precision"],
            recall=data["recall"],
            f1=data["f1"],
            false_positive_count=data["false_positive_count"],
            false_negative_count=data["false_negative_count"],
            critical_miss_count=data["critical_miss_count"],
            rule_scores=[RuleScore.from_dict(item) for item in data["rule_scores"]],
        )


@dataclass(slots=True)
class ReviewReport:
    id: str
    created_at: str
    engine_name: str
    task_state: TaskState
    contract: ContractDocument
    rule_pack: RulePack
    findings: list[ReviewFinding]
    metrics: ReviewMetrics
    audit_log: list[AuditEvent]
    digest: ReportDigest | None = None
    scorecard: ReviewScorecard | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReviewReport":
        return cls(
            id=data["id"],
            created_at=data["created_at"],
            engine_name=data["engine_name"],
            task_state=data["task_state"],
            contract=ContractDocument.from_dict(data["contract"]),
            rule_pack=RulePack.from_dict(data["rule_pack"]),
            findings=[ReviewFinding.from_dict(item) for item in data["findings"]],
            metrics=ReviewMetrics.from_dict(data["metrics"]),
            audit_log=[AuditEvent.from_dict(item) for item in data["audit_log"]],
            digest=ReportDigest.from_dict(data["digest"]) if data.get("digest") else None,
            scorecard=ReviewScorecard.from_dict(data["scorecard"]) if data.get("scorecard") else None,
        )
