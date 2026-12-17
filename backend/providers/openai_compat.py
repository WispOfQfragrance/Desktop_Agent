"""OpenAI Chat Completions 协议实现 — DeepSeek / OpenAI / Moonshot / 任何兼容 base_url 都能走这个。

config 需要:
  llm_provider: "openai" | "deepseek" | "moonshot" | ... (只决定默认 base_url)
  llm_api_key: str
  llm_base_url: str  (如果显式给了就覆盖默认)
  llm_model: str
"""

from __future__ import annotations
import httpx
from typing import Optional
from utils.logger import get_logger
from .base import LLMProvider

logger = get_logger("providers.openai_compat")

DEFAULT_BASE_URLS: dict[str, str] = {
    "openai":    "https://api.openai.com/v1",
    "deepseek":  "https://api.deepseek.com/v1",
    "moonshot":  "https://api.moonshot.cn/v1",
    "qwen":      "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "zhipu":     "https://open.bigmodel.cn/api/paas/v4",
}


class OpenAICompatProvider(LLMProvider):
    def __init__(self, provider_id: str, config: dict):
        self.name = provider_id
        api_key = config.get("llm_api_key") or ""
        explicit_url = config.get("llm_base_url")

        base_url = explicit_url or DEFAULT_BASE_URLS.get(provider_id, "https://api.openai.com/v1")
        self.base_url = base_url.rstrip("/")

        self.model = config.get("llm_model", "gpt-4o-mini")
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    async def chat(
        self,
        messages: list[dict],
        *,
        temperature: float = 0.7,
        max_tokens: int = 500,
        timeout: Optional[float] = None,
    ) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        async with httpx.AsyncClient(timeout=timeout or 30.0) as client:
            resp = await client.post(url, headers=self.headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"].get("content", "")
            return content.strip() if isinstance(content, str) else str(content)
