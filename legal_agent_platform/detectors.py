from __future__ import annotations

import json
import re

from .llm import LLMSettingsStore, OpenAICompatibleClient
from .models import ContractDocument, EvidenceItem, ReviewFinding, RuleTemplate


def _suggested_revision(rule: RuleTemplate) -> str:
    if rule.draft_clause and rule.draft_clause != "N/A":
        return rule.draft_clause
    if rule.alternative_clause_1 and rule.alternative_clause_1 != "N/A":
        return rule.alternative_clause_1
    return rule.review_requirement


def _followup(rule: RuleTemplate) -> str:
    parts = [item for item in [rule.followup_1, rule.followup_2] if item and item != "N/A"]
    return "；".join(parts)


def _evidence(document: ContractDocument, refs: list[int]) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for ref in sorted(set(refs)):
        paragraph = document.paragraph(ref)
        if paragraph:
            items.append(EvidenceItem(paragraph_index=ref, text=paragraph.text))
    return items


def _paragraph_indexes(document: ContractDocument, keywords: list[str], *, require_all: bool = False) -> list[int]:
    return [item.index for item in document.find_paragraphs(keywords, require_all=require_all)]


def _coerce_refs(document: ContractDocument, refs: list[int]) -> list[int]:
    return [ref for ref in sorted(set(refs)) if document.paragraph(ref)]


def _normalize_confidence(value: object, fallback: float) -> float:
    if isinstance(value, (int, float)):
        return max(0.0, min(0.99, float(value)))
    normalized = str(value or "").strip().lower()
    if not normalized:
        return fallback
    confidence_map = {
        "high": 0.9,
        "medium": 0.7,
        "low": 0.5,
        "高": 0.9,
        "中": 0.7,
        "低": 0.5,
    }
    if normalized in confidence_map:
        return confidence_map[normalized]
    try:
        return max(0.0, min(0.99, float(normalized)))
    except ValueError:
        return fallback


_GENERIC_STOP_TERMS = {
    "甲方",
    "乙方",
    "合同",
    "条款",
    "规则",
    "要求",
    "说明",
    "检查项",
    "服务",
    "项目",
    "设置",
    "优先",
    "存在",
    "应",
    "应当",
    "不得",
    "不应",
    "必须",
    "需要",
    "可以",
    "进行",
    "约定",
    "相关",
    "当前",
    "标准",
}


def _semantic_terms(rule: RuleTemplate) -> list[str]:
    terms: list[str] = []
    direct_terms = rule.keywords + rule.must_include_any + rule.must_exclude_any + [rule.title]
    for item in direct_terms:
        term = item.strip()
        if 1 < len(term) <= 24 and term not in _GENERIC_STOP_TERMS:
            terms.append(term)

    joined = " ".join([rule.review_requirement, rule.review_note]).strip()
    for part in re.split(r"[,\n，。；;、（）()：:/ ]+", joined):
        token = part.strip()
        if not token:
            continue
        if 1 < len(token) <= 24 and token not in _GENERIC_STOP_TERMS:
            terms.append(token)
        for sub in re.split(r"(?:应当|不得|不应|优先|设置|为准|赋予|以及|或者|或|和|及|需|应|可|如选择|选择)", token):
            sub = sub.strip()
            if 1 < len(sub) <= 24 and sub not in _GENERIC_STOP_TERMS:
                terms.append(sub)
    return list(dict.fromkeys(terms))


def _semantic_context_refs(document: ContractDocument, rule: RuleTemplate, fallback: ReviewFinding) -> list[int]:
    if len(document.paragraphs) <= 120:
        return [item.index for item in document.paragraphs]

    refs: list[int] = [item.paragraph_index for item in fallback.evidence]
    for term in _semantic_terms(rule)[:40]:
        refs.extend(_paragraph_indexes(document, [term]))

    expanded: set[int] = set()
    for ref in refs:
        expanded.update({ref - 1, ref, ref + 1})
    context_refs = _coerce_refs(document, list(expanded))
    if context_refs:
        return context_refs[:50]
    return [item.index for item in document.paragraphs[:60]]


def _finding(
    document: ContractDocument,
    rule: RuleTemplate,
    *,
    status: str,
    summary: str,
    rationale: str,
    evidence_refs: list[int] | None = None,
    confidence: float = 0.8,
    suggested_revision: str | None = None,
    followup: str | None = None,
) -> ReviewFinding:
    refs = evidence_refs or []
    return ReviewFinding(
        rule_id=rule.id,
        sequence=rule.sequence,
        title=rule.title,
        status=status,  # type: ignore[arg-type]
        severity=rule.severity,
        summary=summary,
        rationale=rationale,
        evidence=_evidence(document, refs),
        suggested_revision=suggested_revision if suggested_revision is not None else _suggested_revision(rule),
        followup=followup if followup is not None else _followup(rule),
        confidence=confidence,
        tool_trace=["parse_contract", "classify_contract", f"detect_rule_{rule.sequence:02d}"],
    )


class GenericRuleLLMReviewer:
    def __init__(self, settings_store: LLMSettingsStore) -> None:
        self.settings_store = settings_store

    def review(
        self,
        document: ContractDocument,
        rule: RuleTemplate,
        fallback: ReviewFinding,
    ) -> ReviewFinding | None:
        settings = self.settings_store.load()
        if not settings.is_configured():
            return None

        context_refs = _semantic_context_refs(document, rule, fallback)
        context_set = set(context_refs)
        context_lines = [
            f"[{paragraph.index}] {paragraph.text}"
            for paragraph in document.paragraphs
            if paragraph.index in context_set
        ]
        prompt_payload = {
            "contract_name": document.name,
            "contract_type": document.contract_type,
            "rule": {
                "id": rule.id,
                "title": rule.title,
                "severity": rule.severity,
                "keywords": rule.keywords,
                "review_requirement": rule.review_requirement,
                "review_note": rule.review_note,
                "suggested_revision": _suggested_revision(rule),
                "followup": _followup(rule),
                "decision_policy": rule.decision_policy,
            },
            "fallback_assessment": {
                "status": fallback.status,
                "summary": fallback.summary,
                "rationale": fallback.rationale,
            },
            "contract_excerpt": "\n".join(context_lines),
        }
        system_prompt = (
            "你是企业法务合同审查助手。请基于合同原文、审查要求和审查说明进行逐条判断，"
            "不要只根据标题关键词是否出现来判断。"
            "返回严格 JSON，不要添加 Markdown。"
            "JSON 字段必须为 status, summary, rationale, evidence_paragraph_indexes, confidence, suggested_revision, followup。"
            "status 仅允许 pass, risk, needs_review, na。"
            "只有在合同已经明确满足审查要求时才输出 pass；"
            "当合同缺失要求、方向相反或保护明显不足时输出 risk；"
            "当存在相关条款但信息不足以稳定下结论时输出 needs_review。"
            "evidence_paragraph_indexes 只能引用给定合同段落编号。"
        )
        user_prompt = "请审查以下合同规则。\n" + json.dumps(prompt_payload, ensure_ascii=False)
        try:
            response = OpenAICompatibleClient(settings).complete_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
        except Exception:
            return None

        status = str(response.get("status", "")).strip()
        if status not in {"pass", "risk", "needs_review", "na"}:
            return None

        refs: list[int] = []
        for value in response.get("evidence_paragraph_indexes", []):
            try:
                refs.append(int(value))
            except (TypeError, ValueError):
                continue
        refs = _coerce_refs(document, refs) or [item.paragraph_index for item in fallback.evidence]
        finding = _finding(
            document,
            rule,
            status=status,
            summary=str(response.get("summary") or fallback.summary).strip(),
            rationale=str(response.get("rationale") or fallback.rationale).strip(),
            evidence_refs=refs[:6],
            confidence=_normalize_confidence(response.get("confidence"), fallback.confidence),
            suggested_revision=str(response.get("suggested_revision") or fallback.suggested_revision).strip(),
            followup=str(response.get("followup") or fallback.followup).strip(),
        )
        finding.tool_trace.append("llm_semantic_review")
        return finding


def detect_generic(document: ContractDocument, rule: RuleTemplate) -> ReviewFinding:
    if rule.applicable_contract_types and document.contract_type not in rule.applicable_contract_types:
        return _finding(
            document,
            rule,
            status="na",
            summary="当前合同类型不适用该规则。",
            rationale=f"规则限定适用于 {', '.join(rule.applicable_contract_types)}，当前合同类型为 {document.contract_type}。",
            confidence=0.95,
            suggested_revision="本规则在当前合同上不应参与主评分。",
        )

    include_terms = rule.must_include_any or rule.keywords
    exclude_terms = rule.must_exclude_any
    include_refs = _paragraph_indexes(document, include_terms[:8]) if include_terms else []
    exclude_refs = _paragraph_indexes(document, exclude_terms[:8]) if exclude_terms else []

    if exclude_refs:
        return _finding(
            document,
            rule,
            status="risk",
            summary="命中了规则定义的禁用词或风险信号。",
            rationale=f"在合同中发现了该规则的禁用触发词：{', '.join(exclude_terms[:5])}。",
            evidence_refs=exclude_refs[:4],
            confidence=0.81,
        )

    if rule.decision_policy == "prohibited":
        if include_refs:
            return _finding(
                document,
                rule,
                status="risk",
                summary="发现了该规则禁止出现的条款或关键词。",
                rationale=f"该规则被标记为禁止型规则，合同已命中：{', '.join(include_terms[:5])}。",
                evidence_refs=include_refs[:4],
                confidence=0.79,
            )
        return _finding(
            document,
            rule,
            status="pass",
            summary="未发现该规则禁止出现的条款。",
            rationale="合同未命中该规则的禁止型关键词，当前可初步判为无风险。",
            confidence=0.72,
            suggested_revision="当前规则点不应误报。",
        )

    if rule.decision_policy == "required":
        if include_refs:
            return _finding(
                document,
                rule,
                status="pass",
                summary="已发现与规则要求相匹配的条款。",
                rationale=f"合同命中了该规则的必要关键词：{', '.join(include_terms[:5])}，系统初步判定为已覆盖。",
                evidence_refs=include_refs[:4],
                confidence=0.66,
            )
        return _finding(
            document,
            rule,
            status="risk",
            summary="未发现该规则要求必须存在的条款。",
            rationale=f"该规则被标记为必备型规则，但合同中未命中关键触发词：{', '.join(include_terms[:5]) or '未配置关键词'}。",
            confidence=0.78,
        )

    if include_refs:
        return _finding(
            document,
            rule,
            status="needs_review",
            summary="检出了与规则相关的条款，需要人工复核。",
            rationale="已命中规则关键词，但仅靠关键词不足以下稳妥结论，建议结合原文进一步判断。",
            evidence_refs=include_refs[:4],
            confidence=0.51,
        )
    return _finding(
        document,
        rule,
        status="needs_review",
        summary="未命中规则关键词，建议人工补看。",
        rationale="当前未检出足够的规则线索，无法仅靠关键词给出稳妥结论。",
        confidence=0.42,
    )


class DetectorRegistry:
    def __init__(self, *, generic_rule_reviewer: GenericRuleLLMReviewer | None = None) -> None:
        self.generic_rule_reviewer = generic_rule_reviewer

    def detect(self, document: ContractDocument, rule: RuleTemplate) -> ReviewFinding:
        baseline = detect_generic(document, rule)
        if self.generic_rule_reviewer:
            refined = self.generic_rule_reviewer.review(document, rule, baseline)
            if refined is not None:
                return refined
        return baseline
