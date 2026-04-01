from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from legal_agent_platform.app import SEED_DIR, SeedCatalog
from legal_agent_platform.storage import PlatformStore
from legal_agent_platform.workflow import ReviewWorkflowRunner


class PlatformWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = SeedCatalog(SEED_DIR)

    def test_procurement_seed_is_available(self) -> None:
        contract = self.catalog.get_contract("procurement-service-demo")
        rule_pack = self.catalog.get_rule_pack("procurement-service-rules")
        self.assertEqual(contract.name, "示例服务合同")
        self.assertEqual(len(rule_pack.rules), 4)

    def test_procurement_workflow_runs_to_completion(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = PlatformStore(Path(temp_dir) / "platform.db")
            runner = ReviewWorkflowRunner(store)
            report = runner.run(
                contract=self.catalog.get_contract("procurement-service-demo"),
                rule_pack=self.catalog.get_rule_pack("procurement-service-rules"),
            )

        self.assertEqual(report.task_state, "completed")
        self.assertEqual(len(report.findings), 4)
        self.assertIn("complete", [event.step for event in report.audit_log])


if __name__ == "__main__":
    unittest.main()
