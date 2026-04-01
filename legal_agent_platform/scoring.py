from __future__ import annotations

from dataclasses import dataclass
from math import isclose

from .models import GoldStandard, GoldStandardRule, ReviewFinding, ReviewReport, ReviewScorecard, RuleScore

WEIGHTS = {
    "hit": 40,
    "accuracy": 30,
    "evidence": 15,
    "suggestion": 10,
    "usability": 5,
}

STATUS_MAP = {
    "命中风险": "risk",
    "无风险": "pass",
    "N/A": "na",
}


@dataclass(slots=True)
class _Confusion:
    tp: int = 0
    fp: int = 0
    fn: int = 0


def _score_hit(expected: str, actual: str) -> int:
    if expected == actual:
        return 5
    if actual == "needs_review":
        return 2
    return 0


def _score_accuracy(expected: str, actual: str) -> int:
    if expected == actual:
        return 5
    if actual == "needs_review":
        return 2
    if expected == "risk" and actual == "pass":
        return 0
    if expected in {"pass", "na"} and actual == "risk":
        return 1
    return 1


def _score_evidence(gold_rule: GoldStandardRule, finding: ReviewFinding) -> int:
    if gold_rule.expected_status in {"无风险", "N/A"} and finding.status == STATUS_MAP[gold_rule.expected_status]:
        return 5
    if not finding.evidence:
        return 1
    finding_refs = {item.paragraph_index for item in finding.evidence}
    gold_refs = set(gold_rule.evidence_refs)
    if finding_refs & gold_refs:
        return 5
    if gold_refs and any(abs(a - b) <= 3 for a in finding_refs for b in gold_refs):
        return 4
    return 3


def _score_suggestion(finding: ReviewFinding) -> int:
    if finding.status in {"pass", "na"}:
        return 5
    if finding.suggested_revision and len(finding.suggested_revision) >= 30:
        return 4
    if finding.suggested_revision:
        return 3
    return 1


def _score_usability(finding: ReviewFinding) -> int:
    signals = 0
    if finding.summary:
        signals += 1
    if finding.rationale:
        signals += 1
    if finding.tool_trace:
        signals += 1
    if finding.confidence >= 0.7:
        signals += 1
    if finding.evidence or finding.status in {"pass", "na"}:
        signals += 1
    return max(1, min(5, signals))


def _weighted(raw_total: float, max_total: float, weight: int) -> float:
    if isclose(max_total, 0.0):
        return 0.0
    return round(raw_total / max_total * weight, 1)


def score_report(report: ReviewReport, gold: GoldStandard) -> ReviewScorecard:
    gold_map = {item.rule_id: item for item in gold.rules}
    findings = {item.sequence: item for item in report.findings}
    confusion = _Confusion()
    false_positive_count = 0
    false_negative_count = 0
    critical_miss_count = 0
    rule_scores: list[RuleScore] = []

    hit_total = accuracy_total = evidence_total = suggestion_total = usability_total = 0
    max_total = len(gold.rules) * 5

    for sequence, gold_rule in gold_map.items():
        finding = findings.get(sequence)
        expected = STATUS_MAP.get(gold_rule.expected_status, "needs_review")
        actual = finding.status if finding else "needs_review"
        if expected == "risk":
            if actual == "risk":
                confusion.tp += 1
            elif actual in {"pass", "na"}:
                confusion.fn += 1
                false_negative_count += 1
                if gold_rule.severity == "高":
                    critical_miss_count += 1
        elif actual == "risk":
            confusion.fp += 1
            false_positive_count += 1

        hit_score = _score_hit(expected, actual)
        accuracy_score = _score_accuracy(expected, actual)
        evidence_score = _score_evidence(gold_rule, finding) if finding else 0
        suggestion_score = _score_suggestion(finding) if finding else 0
        usability_score = _score_usability(finding) if finding else 0

        hit_total += hit_score
        accuracy_total += accuracy_score
        evidence_total += evidence_score
        suggestion_total += suggestion_score
        usability_total += usability_score

        notes = ""
        if expected != actual:
            notes = f"期望为 {gold_rule.expected_status}，实际为 {actual}"
        else:
            notes = "与金标准方向一致"

        rule_scores.append(
            RuleScore(
                rule_id=sequence,
                title=gold_rule.title,
                expected_status=gold_rule.expected_status,
                actual_status=actual,
                hit_score=hit_score,
                accuracy_score=accuracy_score,
                evidence_score=evidence_score,
                suggestion_score=suggestion_score,
                usability_score=usability_score,
                notes=notes,
            )
        )

    precision = round(confusion.tp / (confusion.tp + confusion.fp), 3) if (confusion.tp + confusion.fp) else 0.0
    recall = round(confusion.tp / (confusion.tp + confusion.fn), 3) if (confusion.tp + confusion.fn) else 0.0
    f1 = round((2 * precision * recall) / (precision + recall), 3) if (precision + recall) else 0.0

    weighted_breakdown = {
        "规则命中率": _weighted(hit_total, max_total, WEIGHTS["hit"]),
        "结论准确率": _weighted(accuracy_total, max_total, WEIGHTS["accuracy"]),
        "证据准确性": _weighted(evidence_total, max_total, WEIGHTS["evidence"]),
        "建议可用性": _weighted(suggestion_total, max_total, WEIGHTS["suggestion"]),
        "输出可用性": _weighted(usability_total, max_total, WEIGHTS["usability"]),
    }
    weighted_total = round(sum(weighted_breakdown.values()), 1)

    return ReviewScorecard(
        weighted_total=weighted_total,
        weighted_breakdown=weighted_breakdown,
        precision=precision,
        recall=recall,
        f1=f1,
        false_positive_count=false_positive_count,
        false_negative_count=false_negative_count,
        critical_miss_count=critical_miss_count,
        rule_scores=rule_scores,
    )
