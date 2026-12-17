"""llm_options — 给用户点宠物弹出来的菜单选项。

现在改成接受 Provider + Persona,不再硬写 httpx。
"""

from __future__ import annotations
import json
import re
from utils.logger import get_logger
from persona.schema import Persona
from providers.base import LLMProvider

logger = get_logger("llm_options")

DEFAULT_SYSTEM_PROMPT = (
    "你是桌面助手的选项生成器。根据上下文生成 3-5 个用户可能想执行的任务选项。\n"
    '只输出 JSON:{"options":[{"id":"短英文id","label":"中文选项"}]}\n'
    "不要输出解释、Markdown 或多余文字。"
)

MAX_LABEL_LEN = 12
ID_PATTERN = re.compile(r"^[a-z0-9_]{1,32}$")


async def generate(
    ctx: dict,
    *,
    provider: LLMProvider,
    persona: Persona,
    config: dict,
    timeout: float = 3.0,
) -> list[dict]:
    if not config.get("llm_enabled", True):
        return []

    system_prompt = persona.options_style or DEFAULT_SYSTEM_PROMPT
    persona_msgs = persona.messages()
    messages = [
        *persona_msgs,
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)},
    ]

    try:
        text = await provider.chat(
            messages,
            temperature=0.7,
            max_tokens=300,
            timeout=timeout,
        )
    except Exception as e:
        logger.warning("LLM options request failed: %s", e)
        return []

    options = _parse_response(text)
    return options[:4]


def _parse_response(text: str) -> list[dict]:
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            return []
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []

    raw = obj.get("options", [])
    result = []
    for item in raw:
        opt_id = str(item.get("id", "")).strip()
        label = str(item.get("label", "")).strip()
        if not ID_PATTERN.match(opt_id):
            continue
        if len(label) > MAX_LABEL_LEN:
            label = label[:MAX_LABEL_LEN]
        if opt_id and label:
            result.append({"id": opt_id, "label": label})
    return result
