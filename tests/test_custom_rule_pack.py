from __future__ import annotations

import io
import unittest

from docx import Document
from legal_agent_platform.detectors import DetectorRegistry
from legal_agent_platform.exports import build_docx_report, build_revised_docx
from legal_agent_platform.models import EvidenceItem, ReviewFinding, ReviewMetrics, ReviewReport, utc_now_iso
from legal_agent_platform.parsers import parse_contract_bytes, parse_rule_pack_from_csv_text


CSV_TEXT = """规则项id,是否启用,风险程度,关键词,检查项,审查要求,审查说明,规则模式,适用合同类型,必备词,禁用词
PROC-001,启用,高,发票,必须约定先开票后付款,检查发票顺序,租金支付前应先收到发票,required,,先开票后付款,收到乙方按约支付后
PROC-002,启用,中,个人担保,不得要求董事个人担保,检查是否存在董事个人担保,如出现则应删除,prohibited,,董事个人担保,
"""


class CustomRulePackTests(unittest.TestCase):
    def test_imported_csv_rule_pack_can_be_detected(self) -> None:
        rule_pack = parse_rule_pack_from_csv_text(
            CSV_TEXT,
            pack_id="custom-procurement-20260401",
            name="采购合同规则包",
            version="2026.04.01",
            description="测试用自定义规则包",
            source="inline.csv",
        )
        contract = parse_contract_bytes(
            "sample.txt",
            "甲方应在收到乙方按约支付后5个工作日内开具发票。本合同存在董事个人担保安排。".encode("utf-8"),
        )
        registry = DetectorRegistry()
        findings = [registry.detect(contract, rule) for rule in rule_pack.rules]
        self.assertEqual(findings[0].status, "risk")
        self.assertEqual(findings[1].status, "risk")

    def test_required_custom_rule_can_pass_when_clause_exists(self) -> None:
        rule_pack = parse_rule_pack_from_csv_text(
            CSV_TEXT,
            pack_id="custom-procurement-20260401",
            name="采购合同规则包",
            version="2026.04.01",
            description="测试用自定义规则包",
            source="inline.csv",
        )
        contract = parse_contract_bytes("sample.txt", "甲方应先开票后付款。".encode("utf-8"))
        finding = DetectorRegistry().detect(contract, rule_pack.rules[0])
        self.assertEqual(finding.status, "pass")
        self.assertIn("已发现与规则要求相匹配的条款", finding.summary)

    def test_docx_export_returns_content(self) -> None:
        rule_pack = parse_rule_pack_from_csv_text(
            CSV_TEXT,
            pack_id="custom-procurement-20260401",
            name="采购合同规则包",
            version="2026.04.01",
            description="测试用自定义规则包",
            source="inline.csv",
        )
        contract = parse_contract_bytes("sample.txt", "甲方应先开票后付款。".encode("utf-8"))
        finding = DetectorRegistry().detect(contract, rule_pack.rules[0])
        report = ReviewReport(
            id="demo",
            created_at=utc_now_iso(),
            engine_name="test",
            task_state="completed",
            contract=contract,
            rule_pack=rule_pack,
            findings=[finding],
            metrics=ReviewMetrics.from_findings([finding]),
            audit_log=[],
            scorecard=None,
        )
        content = build_docx_report(report)
        self.assertGreater(len(content), 1000)

    def test_revised_docx_includes_comment_and_revision_block(self) -> None:
        source = Document()
        source.add_paragraph("乙方到货、安装、调试不符合约定时，甲方处理方式未明确。")
        buffer = io.BytesIO()
        source.save(buffer)
        source_bytes = buffer.getvalue()

        rule_pack = parse_rule_pack_from_csv_text(
            CSV_TEXT,
            pack_id="custom-procurement-20260401",
            name="采购合同规则包",
            version="2026.04.01",
            description="测试用自定义规则包",
            source="inline.csv",
        )
        contract = parse_contract_bytes("sample.docx", source_bytes)
        finding = ReviewFinding(
            rule_id=rule_pack.rules[0].id,
            sequence=1,
            title="交付验收",
            status="risk",
            severity="高",
            summary="合同没有明确赋予甲方解除权。",
            rationale="当前条款只描述问题，没有给出甲方拒收、整改、解除合同等完整救济。",
            evidence=[EvidenceItem(paragraph_index=1, text=contract.paragraphs[0].text)],
            suggested_revision="乙方到货、安装、调试不符合约定的，甲方有权要求整改、拒绝接受服务，并可解除合同及追责。",
            followup="核对是否需要同步调整验收与付款节点。",
            confidence=0.88,
            tool_trace=["test"],
        )
        report = ReviewReport(
            id="demo",
            created_at=utc_now_iso(),
            engine_name="test",
            task_state="completed",
            contract=contract,
            rule_pack=rule_pack,
            findings=[finding],
            metrics=ReviewMetrics.from_findings([finding]),
            audit_log=[],
            scorecard=None,
        )

        revised_bytes = build_revised_docx(report, source_bytes)
        revised_doc = Document(io.BytesIO(revised_bytes))

        self.assertGreater(len(revised_doc.comments), 0)
        self.assertIn("LexFlow 建议替换文本", "\n".join(p.text for p in revised_doc.paragraphs))


if __name__ == "__main__":
    unittest.main()
