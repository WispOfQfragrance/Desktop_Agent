"""LLM Provider 抽象基类 — 所有 Provider 必须实现 `chat`。

Provider 只负责:把 messages 发给某个 LLM,返回文本回复。
不负责 system prompt、工具定义、JSON 解析 — 那些在上层(planner/llm_options)。
"""

from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Optional


class LLMProvider(ABC):
    """统一接口。子类构造时从 config 拿自己需要的字段。"""

    name: str = "base"

    @abstractmethod
    async def chat(
        self,
        messages: list[dict],
        *,
        temperature: float = 0.7,
        max_tokens: int = 500,
        timeout: Optional[float] = None,
    ) -> str:
        """发 chat completion,返回 message.content 字符串。失败抛异常,不吞。"""
        ...
