"""Ollama 本地模型 — 走 /api/chat,不用 api_key。"""

from __future__ import annotations
import httpx
from typing import Optional
from utils.logger import get_logger
from .base import LLMProvider

logger = get_logger("providers.ollama")


class OllamaProvider(LLMProvider):
    def __init__(self, config: dict):
        self.name = "ollama"
        self.base_url = (config.get("llm_base_url") or "http://localhost:11434").rstrip("/")
        self.model = config.get("llm_model", "qwen2.5:7b")

    async def chat(
        self,
        messages: list[dict],
        *,
        temperature: float = 0.7,
        max_tokens: int = 500,
        timeout: Optional[float] = None,
    ) -> str:
        url = f"{self.base_url}/api/chat"
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        async with httpx.AsyncClient(timeout=timeout or 60.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            content = data.get("message", {}).get("content", "")
            return content.strip() if isinstance(content, str) else str(content)
