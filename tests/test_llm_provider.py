from __future__ import annotations

import unittest

from legal_agent_platform.llm import normalize_temperature


class LLMProviderTests(unittest.TestCase):
    def test_kimi_k25_temperature_is_forced_to_one(self) -> None:
        self.assertEqual(normalize_temperature(model="kimi-k2.5", temperature=0.2), 1.0)
        self.assertEqual(normalize_temperature(model="KIMI-K2.5", temperature=2.0), 1.0)

    def test_other_models_keep_requested_temperature(self) -> None:
        self.assertEqual(normalize_temperature(model="gpt-4.1", temperature=0.2), 0.2)


if __name__ == "__main__":
    unittest.main()
