from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from legal_agent_platform.app import create_app
from legal_agent_platform.models import format_display_time
from legal_agent_platform.storage import PlatformStore


class TimeDisplayTests(unittest.TestCase):
    def test_format_display_time_converts_to_beijing_time(self) -> None:
        self.assertEqual(
            format_display_time("2026-04-01T03:31:59+00:00"),
            "2026-04-01 11:31:59 北京时间",
        )

    def test_history_page_renders_localized_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            from unittest.mock import patch

            with (
                patch("legal_agent_platform.app.DB_PATH", temp_root / "platform.db"),
                patch("legal_agent_platform.app.LLM_SETTINGS_PATH", temp_root / "llm_settings.json"),
                patch("legal_agent_platform.app.SOURCE_DOCS_DIR", temp_root / "source_docs"),
            ):
                store = PlatformStore(temp_root / "platform.db")
                store.create_task(
                    "demo-task",
                    contract_name="演示合同",
                    contract_type="GENERAL",
                    rule_pack_id="demo-pack",
                )
                client = TestClient(create_app())
                response = client.get("/history")

        self.assertEqual(response.status_code, 200)
        self.assertIn("北京时间", response.text)
        self.assertNotIn("+00:00", response.text)


if __name__ == "__main__":
    unittest.main()
