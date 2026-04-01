from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from legal_agent_platform.app import SEED_DIR, SeedCatalog
from legal_agent_platform.digest import DigestEnhancer
from legal_agent_platform.llm import LLMSettingsStore
from legal_agent_platform.storage import PlatformStore
from legal_agent_platform.workflow import ReviewWorkflowRunner


class DigestAndSettingsTests(unittest.TestCase):
    def test_workflow_builds_rule_digest_when_llm_not_configured(self) -> None:
        catalog = SeedCatalog(SEED_DIR)
        with tempfile.TemporaryDirectory() as temp_dir:
            runtime_dir = Path(temp_dir)
            store = PlatformStore(runtime_dir / "platform.db")
            settings_store = LLMSettingsStore(runtime_dir / "llm_settings.json")
            runner = ReviewWorkflowRunner(store, digest_enhancer=DigestEnhancer(settings_store))

            report = runner.run(
                contract=catalog.get_contract("procurement-service-demo"),
                rule_pack=catalog.get_rule_pack("procurement-service-rules"),
            )

        self.assertIsNotNone(report.digest)
        self.assertEqual(report.digest.generated_by, "rules")  # type: ignore[union-attr]
        self.assertGreater(len(report.digest.executive_summary), 10)  # type: ignore[union-attr]
        self.assertIn("summarize_report", [event.step for event in report.audit_log])

    def test_settings_store_preserves_existing_api_key_on_blank_update(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            settings_store = LLMSettingsStore(Path(temp_dir) / "llm_settings.json")
            settings_store.update(
                enabled=True,
                provider="openai_compatible",
                provider_label="Kimi 2.5",
                base_url="https://example.com/v1",
                model="kimi-k2.5",
                api_key="secret-key-001",
                temperature=0.1,
                timeout_seconds=45,
            )
            updated = settings_store.update(
                enabled=True,
                provider="openai_compatible",
                provider_label="Kimi 2.5",
                base_url="https://example.com/v1",
                model="kimi-k2.5",
                api_key="",
                temperature=0.2,
                timeout_seconds=60,
            )

        self.assertEqual(updated.api_key, "secret-key-001")
        self.assertTrue(updated.is_configured())


if __name__ == "__main__":
    unittest.main()
