from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from legal_agent_platform.app import SEED_DIR, SeedCatalog
from legal_agent_platform.digest import DigestEnhancer, build_rule_digest
from legal_agent_platform.llm import LLMSettingsStore
from legal_agent_platform.workflow import ReviewWorkflowRunner
from legal_agent_platform.storage import PlatformStore


class DigestEnhancementTests(unittest.TestCase):
    def test_enhancer_uses_model_output_when_available(self) -> None:
        catalog = SeedCatalog(SEED_DIR)
        with tempfile.TemporaryDirectory() as temp_dir:
            runtime_dir = Path(temp_dir)
            settings_store = LLMSettingsStore(runtime_dir / "llm_settings.json")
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
            store = PlatformStore(runtime_dir / "platform.db")
            runner = ReviewWorkflowRunner(store)
            report = runner.run(
                contract=catalog.get_contract("procurement-service-demo"),
                rule_pack=catalog.get_rule_pack("procurement-service-rules"),
            )
            enhancer = DigestEnhancer(settings_store)

            with patch("legal_agent_platform.digest.OpenAICompatibleClient.complete_json") as mocked_complete:
                mocked_complete.return_value = {
                    "executive_summary": "模型摘要",
                    "risk_overview": ["风险一"],
                    "next_actions": ["动作一"],
                    "reviewer_flags": ["标记一"],
                }
                digest = enhancer.build_digest(
                    contract_name=report.contract.name,
                    metrics=report.metrics,
                    findings=report.findings,
                )

        self.assertEqual(digest.executive_summary, "模型摘要")
        self.assertEqual(digest.generated_by, "Kimi 2.5")
        self.assertEqual(digest.model_name, "kimi-k2.5")

    def test_rule_digest_is_still_available_without_llm(self) -> None:
        catalog = SeedCatalog(SEED_DIR)
        store = PlatformStore(Path(tempfile.gettempdir()) / "lexflow-digest-test.db")
        runner = ReviewWorkflowRunner(store)
        report = runner.run(
            contract=catalog.get_contract("procurement-service-demo"),
            rule_pack=catalog.get_rule_pack("procurement-service-rules"),
        )
        digest = build_rule_digest(
            contract_name=report.contract.name,
            metrics=report.metrics,
            findings=report.findings,
        )
        self.assertEqual(digest.generated_by, "rules")


if __name__ == "__main__":
    unittest.main()
