from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from legal_agent_platform.detectors import DetectorRegistry, GenericRuleLLMReviewer
from legal_agent_platform.llm import LLMSettingsStore
from legal_agent_platform.parsers import parse_contract_bytes, parse_rule_pack_from_csv_text


CSV_NO_POLICY = """是否启用,风险程度,关键词,检查项,审查要求,审查说明
启用,高,交付验收 到货验收,交付验收,到货、安装不合格应赋予甲方解除权,应约定到货、安装、调试不符合约定的，甲方有权要求乙方整改、解除合同及追责。
"""


class SemanticRuleReviewTests(unittest.TestCase):
    def test_csv_without_explicit_policy_defaults_to_contextual(self) -> None:
        rule_pack = parse_rule_pack_from_csv_text(
            CSV_NO_POLICY,
            pack_id="custom-service-001",
            name="服务采购规则包",
            version="2026.04.01",
            description="测试",
            source="inline.csv",
        )
        self.assertEqual(rule_pack.rules[0].decision_policy, "contextual")
        self.assertEqual(rule_pack.rules[0].must_include_any, [])

    def test_generic_rule_review_can_use_llm_semantics(self) -> None:
        rule_pack = parse_rule_pack_from_csv_text(
            CSV_NO_POLICY,
            pack_id="custom-service-001",
            name="服务采购规则包",
            version="2026.04.01",
            description="测试",
            source="inline.csv",
        )
        contract = parse_contract_bytes(
            "demo.txt",
            "乙方到货、安装、调试不符合约定的，甲方有权拒绝接受服务，并可单方面解除合同。".encode("utf-8"),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            settings_store = LLMSettingsStore(Path(temp_dir) / "llm_settings.json")
            settings_store.update(
                enabled=True,
                provider="openai_compatible",
                provider_label="Kimi 2.5",
                base_url="https://api.moonshot.cn/v1",
                model="kimi-k2.5",
                api_key="demo-key",
                temperature=1.0,
                timeout_seconds=30,
            )
            registry = DetectorRegistry(generic_rule_reviewer=GenericRuleLLMReviewer(settings_store))
            with patch("legal_agent_platform.detectors.OpenAICompatibleClient.complete_json") as mocked_complete:
                mocked_complete.return_value = {
                    "status": "pass",
                    "summary": "合同已明确赋予甲方解除权。",
                    "rationale": "安装、调试不合格时甲方可拒绝接受服务并解除合同，满足规则要求。",
                    "evidence_paragraph_indexes": [1],
                    "confidence": "high",
                    "suggested_revision": "当前条款可保留。",
                    "followup": "无",
                }
                finding = registry.detect(contract, rule_pack.rules[0])

        self.assertEqual(finding.status, "pass")
        self.assertIn("解除权", finding.summary)
        self.assertGreaterEqual(finding.confidence, 0.9)
        self.assertIn("llm_semantic_review", finding.tool_trace)


if __name__ == "__main__":
    unittest.main()
