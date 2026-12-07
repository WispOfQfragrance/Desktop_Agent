import asyncio
import json
import re
import httpx
from utils.logger import get_logger

logger = get_logger("llm_options")

SYSTEM_PROMPT = (
    "你是桌面助手的选项生成器。根据上下文生成 3-5 个用户可能想执行的任务选项。\n"
    '只输出 JSON：{"options":[{"id":"短英文id","label":"中文选项"}]}\n'
    "不要输出解释、Markdown 或多余文字。"
)

MAX_LABEL_LEN = 12
ID_PATTERN = re.compile(r"^[a-z0-9_]{1,32}$")


async def generate(ctx: dict, config: dict, timeout: float = 3.0) -> list[dict]:
    if not config.get("llm_enabled", True):
        return []

    url = f"{config.get('llm_base_url', 'https://api.openai.com/v1').rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {config.get('llm_api_key', '')}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": config.get("llm_model", "gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)},
        ],
        "temperature": 0.7,
        "max_tokens": 300,
    }

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"].strip()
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