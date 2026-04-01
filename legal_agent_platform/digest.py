from __future__ import annotations

import json
from dataclasses import asdict

from .llm import LLMSettings, LLMSettingsStore, OpenAICompatibleClient
from .models import ReportDigest, ReviewFinding, ReviewMetrics


def build_rule_digest(*, contract_name: str, metrics: ReviewMetrics, findings: list[ReviewFinding]) -> ReportDigest:
    risk_findings = [item for item in findings if item.status == "risk"]
    top_risks = sorted(
        risk_findings,
        key=lambda item: (item.severity != "高", item.sequence),
    )[:4]
    executive_summary = (
        f"本次对《{contract_name}》进行了 {len(findings)} 条规则审查，"
        f"识别出 {metrics.risk_count} 项风险、{metrics.pass_count} 项通过、"
        f"{metrics.na_count} 项不适用、{metrics.needs_review_count} 项待复核。"
    )
    risk_overview = [
        f"规则 {item.sequence}《{item.title}》：{item.summary}"
        for item in top_risks
    ] or ["当前未识别出明确风险。"]
    next_actions = []
    for item in top_risks:
        if item.followup:
            next_actions.append(f"规则 {item.sequence}：{item.followup}")
        elif item.suggested_revision:
            next_actions.append(f"规则 {item.sequence}：优先按建议修订条款推进。")
    if not next_actions:
        next_actions.append("当前结果以结构化审查结论为主，无额外动作项。")
    reviewer_flags = []
    for item in findings:
        if item.status == "needs_review":
            reviewer_flags.append(f"规则 {item.sequence} 需要人工复核。")
        if item.status == "na":
            reviewer_flags.append(f"规则 {item.sequence} 当前合同不适用。")
    if not reviewer_flags:
        reviewer_flags.append("当前无额外人工复核标记。")
    return ReportDigest(
        executive_summary=executive_summary,
        risk_overview=risk_overview,
        next_actions=next_actions[:5],
        reviewer_flags=reviewer_flags[:5],
        generated_by="rules",
        model_name="",
    )


class DigestEnhancer:
    def __init__(self, settings_store: LLMSettingsStore) -> None:
        self.settings_store = settings_store

    def build_digest(self, *, contract_name: str, metrics: ReviewMetrics, findings: list[ReviewFinding]) -> ReportDigest:
        base_digest = build_rule_digest(contract_name=contract_name, metrics=metrics, findings=findings)
        settings = self.settings_store.load()
        if not settings.is_configured():
            return base_digest
        try:
            return self._enhance_with_llm(
                base_digest=base_digest,
                contract_name=contract_name,
                settings=settings,
                findings=findings,
            )
        except Exception:
            return base_digest

    def _enhance_with_llm(
        self,
        *,
        base_digest: ReportDigest,
        contract_name: str,
        settings: LLMSettings,
        findings: list[ReviewFinding],
    ) -> ReportDigest:
        client = OpenAICompatibleClient(settings)
        high_signal = [
            {
                "rule": item.sequence,
                "title": item.title,
                "status": item.status,
                "severity": item.severity,
                "summary": item.summary,
                "rationale": item.rationale,
                "followup": item.followup,
            }
            for item in findings
            if item.status in {"risk", "needs_review"}
        ][:8]
        system_prompt = (
            "你是企业法务审查助手。请基于结构化审查结果，输出严格 JSON。"
            "不要添加 Markdown，不要解释。"
        )
        user_prompt = (
            "请把以下法务审查结果整理成更适合法务负责人阅读的简报，"
            "返回 JSON，字段必须是 executive_summary, risk_overview, next_actions, reviewer_flags。\n"
            f"合同名称: {contract_name}\n"
            f"基础摘要: {json.dumps(asdict(base_digest), ensure_ascii=False)}\n"
            f"高信号发现: {json.dumps(high_signal, ensure_ascii=False)}"
        )
        data = client.complete_json(system_prompt=system_prompt, user_prompt=user_prompt)
        return ReportDigest(
            executive_summary=data.get("executive_summary", base_digest.executive_summary),
            risk_overview=list(data.get("risk_overview", base_digest.risk_overview))[:5],
            next_actions=list(data.get("next_actions", base_digest.next_actions))[:5],
            reviewer_flags=list(data.get("reviewer_flags", base_digest.reviewer_flags))[:5],
            generated_by=settings.provider_label or settings.provider,
            model_name=settings.model,
        )
