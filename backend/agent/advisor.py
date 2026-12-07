import asyncio
import json
import httpx
from utils.logger import get_logger

logger = get_logger("advisor")

SYSTEM_PROMPT = (
    "你是一个桌面助手角色，一只可爱的小角色站在用户屏幕上。\n"
    "你能看到角色附近打开的窗口列表。\n"
    "请给用户一个简短、自然、像朋友一样的建议或吐槽，20-50字。\n"
    "不要说'根据窗口列表'之类的话，直接说内容。中文。"
)


async def suggest(context: dict, config: dict, timeout: float = 6.0) -> str:
    if not config.get("llm_enabled", True):
        return ""

    api_key = config.get("llm_api_key", "")
    base_url = config.get("llm_base_url", "https://api.deepseek.com/v1").rstrip("/")
    model = config.get("llm_model", "deepseek-chat")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    nearby = context.get("nearby_windows", [])

    user_text = "角色附近打开的窗口：\n"
    for w in nearby[:6]:
        user_text += f"- {w['category']}：{w['title']}\n"
    if not nearby:
        user_text += "(附近没有检测到其他窗口)\n"
    user_text += "\n请给出建议。"

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_text},
    ]

    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.85,
        "max_tokens": 150,
    }

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
            if resp.status_code != 200:
                print(f"[advisor] HTTP {resp.status_code}: {resp.text[:300]}", flush=True)
                return ""
            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        logger.warning("advisor LLM request failed: %s", e)
        return ""