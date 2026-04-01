from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen


@dataclass(slots=True)
class LLMSettings:
    enabled: bool = False
    provider: str = "openai_compatible"
    provider_label: str = "OpenAI Compatible"
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    temperature: float = 0.2
    timeout_seconds: int = 60

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LLMSettings":
        return cls(
            enabled=bool(data.get("enabled", False)),
            provider=data.get("provider", "openai_compatible"),
            provider_label=data.get("provider_label", "OpenAI Compatible"),
            base_url=data.get("base_url", ""),
            api_key=data.get("api_key", ""),
            model=data.get("model", ""),
            temperature=float(data.get("temperature", 0.2)),
            timeout_seconds=int(data.get("timeout_seconds", 60)),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def is_configured(self) -> bool:
        return self.enabled and bool(self.base_url and self.api_key and self.model)

    def masked_api_key(self) -> str:
        if not self.api_key:
            return ""
        if len(self.api_key) <= 8:
            return "*" * len(self.api_key)
        return f"{self.api_key[:4]}{'*' * (len(self.api_key) - 8)}{self.api_key[-4:]}"


class LLMSettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> LLMSettings:
        if not self.path.exists():
            return LLMSettings()
        return LLMSettings.from_dict(json.loads(self.path.read_text(encoding="utf-8")))

    def save(self, settings: LLMSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(settings.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def update(
        self,
        *,
        enabled: bool,
        provider: str,
        provider_label: str,
        base_url: str,
        model: str,
        api_key: str,
        temperature: float,
        timeout_seconds: int,
    ) -> LLMSettings:
        current = self.load()
        new_key = api_key if api_key else current.api_key
        settings = LLMSettings(
            enabled=enabled,
            provider=provider,
            provider_label=provider_label,
            base_url=base_url.strip(),
            model=model.strip(),
            api_key=new_key.strip(),
            temperature=temperature,
            timeout_seconds=timeout_seconds,
        )
        self.save(settings)
        return settings


def normalize_chat_endpoint(base_url: str) -> str:
    stripped = base_url.rstrip("/")
    if stripped.endswith("/chat/completions"):
        return stripped
    if stripped.endswith("/v1"):
        return stripped + "/chat/completions"
    return urljoin(stripped + "/", "chat/completions")


def normalize_temperature(*, model: str, temperature: float) -> float:
    normalized_model = model.strip().lower()
    if normalized_model == "kimi-k2.5":
        return 1.0
    return temperature


class OpenAICompatibleClient:
    def __init__(self, settings: LLMSettings) -> None:
        self.settings = settings

    def complete_json(self, *, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        endpoint = normalize_chat_endpoint(self.settings.base_url)
        payload = {
            "model": self.settings.model,
            "temperature": normalize_temperature(
                model=self.settings.model,
                temperature=self.settings.temperature,
            ),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        request = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.settings.api_key}",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.settings.timeout_seconds) as response:
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            message = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"LLM HTTP {exc.code}: {message}") from exc
        except URLError as exc:
            raise RuntimeError(f"LLM network error: {exc.reason}") from exc

        data = json.loads(body)
        content = data["choices"][0]["message"]["content"]
        return _extract_json(content)


def _extract_json(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.startswith("json"):
            stripped = stripped[4:].strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(stripped[start : end + 1])
        raise
