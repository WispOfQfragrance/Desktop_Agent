"""Factory — 从 config 生成 Provider。找不到就报。"""

from __future__ import annotations
from utils.logger import get_logger
from .base import LLMProvider
from .openai_compat import OpenAICompatProvider
from .ollama import OllamaProvider

logger = get_logger("providers.factory")

# 注册:key 是 config 里 llm_provider 的值
_REGISTRY: dict[str, type[LLMProvider]] = {
    "ollama": OllamaProvider,
}


def register(provider_id: str, cls: type[LLMProvider]) -> None:
    _REGISTRY[provider_id] = cls


def make_provider(config: dict) -> LLMProvider:
    """从 config 里挑 provider。

    规则:
      - llm_provider == "ollama" → OllamaProvider
      - 其他值(openai / deepseek / moonshot / qwen / zhipu / 自定义) → OpenAICompatProvider
        但如果显式注册过,用注册的
      - 没配 llm_provider → 读 llm_base_url 猜,再不行默认 deepseek
    """
    provider_id = (config.get("llm_provider") or "").strip().lower()

    # 先看有没有显式注册
    if provider_id in _REGISTRY:
        return _REGISTRY[provider_id](config)

    # ollama 显式处理
    if provider_id == "ollama":
        return OllamaProvider(config)

    # 兼容协议的都走这
    if not provider_id:
        # 没填,从 base_url 猜
        base = (config.get("llm_base_url") or "").lower()
        if "deepseek" in base:
            provider_id = "deepseek"
        elif "openai" in base:
            provider_id = "openai"
        elif "ollama" in base or "11434" in base:
            return OllamaProvider(config)
        else:
            provider_id = "deepseek"  # 默认

    return OpenAICompatProvider(provider_id, config)
