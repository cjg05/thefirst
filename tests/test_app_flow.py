from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from legal_agent_platform.app import create_app
from legal_agent_platform.llm import LLMSettingsStore


def _fake_complete_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, object]:
    if "高信号发现" in user_prompt or "executive_summary" in user_prompt:
        return {
            "executive_summary": "模型摘要",
            "risk_overview": ["风险摘要"],
            "next_actions": ["后续动作"],
            "reviewer_flags": ["人工复核"],
        }
    return {
        "status": "needs_review",
        "summary": "模型已输出通用审查意见。",
        "rationale": "当前条款存在需要进一步核查的事项。",
        "evidence_paragraph_indexes": [1],
        "confidence": "medium",
        "suggested_revision": "建议补充明确、可执行的条款表达。",
        "followup": "请业务与法务共同复核。",
    }


class AppFlowTests(unittest.TestCase):
    def test_homepage_only_shows_real_contract_review(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            with (
                patch("legal_agent_platform.app.DB_PATH", temp_root / "platform.db"),
                patch("legal_agent_platform.app.LLM_SETTINGS_PATH", temp_root / "llm_settings.json"),
                patch("legal_agent_platform.app.SOURCE_DOCS_DIR", temp_root / "source_docs"),
            ):
                client = TestClient(create_app())
                response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("真实合同审查", response.text)
        self.assertNotIn("样本审查台", response.text)

    def test_upload_without_rule_pack_uses_skill_review(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            settings_store = LLMSettingsStore(temp_root / "llm_settings.json")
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
            with (
                patch("legal_agent_platform.app.DB_PATH", temp_root / "platform.db"),
                patch("legal_agent_platform.app.LLM_SETTINGS_PATH", temp_root / "llm_settings.json"),
                patch("legal_agent_platform.app.SOURCE_DOCS_DIR", temp_root / "source_docs"),
                patch("legal_agent_platform.llm.OpenAICompatibleClient.complete_json", new=_fake_complete_json),
            ):
                client = TestClient(create_app())
                response = client.post(
                    "/reviews/upload",
                    data={
                        "rule_pack_id": "",
                        "skill_id": "general-contract-review",
                        "gold_standard_id": "",
                        "pasted_text": "甲方应在验收合格后付款，争议提交有管辖权法院处理。",
                    },
                    follow_redirects=False,
                )
                task_location = response.headers["location"]
                task_response = client.get(task_location, follow_redirects=False)

        self.assertEqual(response.status_code, 303)
        self.assertTrue(task_location.startswith("/tasks/"))
        self.assertEqual(task_response.status_code, 303)
        self.assertTrue(task_response.headers["location"].startswith("/reports/"))

    def test_password_gate_requires_login_and_allows_successful_entry(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            with (
                patch("legal_agent_platform.app.DB_PATH", temp_root / "platform.db"),
                patch("legal_agent_platform.app.LLM_SETTINGS_PATH", temp_root / "llm_settings.json"),
                patch("legal_agent_platform.app.SOURCE_DOCS_DIR", temp_root / "source_docs"),
                patch.dict(os.environ, {"LEXFLOW_ACCESS_PASSWORD": "demo-pass-2026"}, clear=False),
            ):
                client = TestClient(create_app())
                blocked = client.get("/", follow_redirects=False)
                login_page = client.get(blocked.headers["location"])
                wrong = client.post(
                    "/login",
                    data={"password": "wrong-pass", "next": "/"},
                    follow_redirects=False,
                )
                allowed = client.post(
                    "/login",
                    data={"password": "demo-pass-2026", "next": "/"},
                    follow_redirects=False,
                )
                home = client.get("/")

        self.assertEqual(blocked.status_code, 303)
        self.assertIn("/login?next=", blocked.headers["location"])
        self.assertEqual(login_page.status_code, 200)
        self.assertEqual(wrong.status_code, 401)
        self.assertIn("访问密码不正确", wrong.text)
        self.assertEqual(allowed.status_code, 303)
        self.assertEqual(allowed.headers["location"], "/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("真实合同审查", home.text)


if __name__ == "__main__":
    unittest.main()
