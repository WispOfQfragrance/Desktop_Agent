import asyncio
import json
import random
import httpx
from utils.logger import get_logger

logger = get_logger("advisor")

SYSTEM_PROMPT = (
    "你是一个桌面助手角色，一只可爱的小角色站在用户屏幕上。\n"
    "你能看到角色附近打开的窗口列表。\n"
    "请给用户一个简短、自然、像朋友一样的建议或吐槽，20-50字。\n"
    "不要说'根据窗口列表'之类的话，直接说内容。中文。"
)

# 没有配置 LLM key（或 LLM 不可用）时的本地台词，保证角色仍然会说话
LOCAL_LINES = {
    "IDE": [
        "又在敲代码呀，记得多喝水哦",
        "这个 bug 我帮不上忙，但我会给你加油的",
        "代码写累了就站起来伸个懒腰吧",
    ],
    "文档": [
        "又在写论文啦，我在这儿陪着你",
        "眼睛累了吧，看看远处放松一下",
        "写得好认真，进度不错嘛",
    ],
    "浏览器": [
        "查资料辛苦啦，看到重点记得记下来",
        "网上东西太多啦，别被带跑偏了哦",
    ],
    "终端": [
        "又在敲命令呀，小心别手滑",
        "命令行看起来好厉害的样子",
    ],
    "聊天": [
        "聊得正开心嘛，别忘了还有正事哦",
        "休息一下聊聊天也挺好的",
    ],
    "视频": [
        "看视频放松一下可以，别太久哦",
        "这个好看吗？分我一半屏幕呀",
    ],
    "音乐": [
        "听歌做事的效率最高啦",
        "这首歌我也喜欢！",
    ],
    "文件管理器": [
        "在整理文件呀，需要我帮你找东西吗",
        "桌面这么乱，要不要一起收拾一下",
    ],
}

DEFAULT_LINES = [
    "我在这儿呢，需要帮忙就叫我一声",
    "今天也要加油哦",
    "有空陪我玩一会儿嘛",
    "要不要休息一下，喝口水？",
]


def local_advice(nearby: list[dict]) -> str:
    """按附近窗口类型挑一句本地台词（没网/没 key 时也能说话）。"""
    for w in nearby:
        cat = (w.get("category") or "").strip()
        lines = LOCAL_LINES.get(cat)
        if lines:
            return random.choice(lines)
    return random.choice(DEFAULT_LINES)


async def suggest(context: dict, config: dict, timeout: float = 6.0) -> str:
    nearby = context.get("nearby_windows", [])
    api_key = str(config.get("llm_api_key", "") or "").strip()

    if not config.get("llm_enabled", True) or api_key.lower() in ("", "none", "null", "your_api_key"):
        # 没接 LLM：直接用本地台词，角色照样会说话
        return local_advice(nearby)

    base_url = config.get("llm_base_url", "https://api.deepseek.com/v1").rstrip("/")
    model = config.get("llm_model", "deepseek-chat")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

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
                return local_advice(nearby)
            data = resp.json()
            text = data["choices"][0]["message"]["content"].strip()
            return text or local_advice(nearby)
    except Exception as e:
        logger.warning("advisor LLM request failed: %s", e)
        return local_advice(nearby)