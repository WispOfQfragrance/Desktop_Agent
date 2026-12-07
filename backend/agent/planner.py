import asyncio
import json
import re
import httpx
from typing import Optional
from utils.logger import get_logger

logger = get_logger("planner")

SYSTEM_PROMPT = (
    "你是桌面任务规划器。根据用户意图和上下文，输出一个 JSON 数组作为执行计划。\n"
    '每个元素格式：{"tool":"工具名","args":{...}}。最多 5 步。\n'
    "可用工具：\n"
    '- move_cursor: {"x":int,"y":int}\n'
    '- click_at: {"x":int,"y":int}\n'
    '- type_text: {"text":str}\n'
    '- press_keys: {"keys":[str,...]}\n'
    '- open_app: {"name":str}\n'
    '- wait: {"ms":int}\n'
    '- bubble: {"text":str}\n'
    "只输出 JSON 数组，不要输出解释或 Markdown。"
)

MACROS: dict[str, list[dict]] = {
    "explain_file": [
        {"tool": "bubble", "args": {"text": "让我看看这个文件..."}},
        {"tool": "press_keys", "args": {"keys": ["ctrl", "shift", "p"]}},
        {"tool": "wait", "args": {"ms": 300}},
        {"tool": "type_text", "args": {"text": "Explain this file"}},
        {"tool": "press_keys", "args": {"keys": ["enter"]}},
    ],
    "run_tests": [
        {"tool": "bubble", "args": {"text": "好，跑一下测试！"}},
        {"tool": "press_keys", "args": {"keys": ["ctrl", "`"]}},
        {"tool": "wait", "args": {"ms": 300}},
        {"tool": "type_text", "args": {"text": "pytest -q"}},
        {"tool": "press_keys", "args": {"keys": ["enter"]}},
    ],
    "tidy_todos": [
        {"tool": "bubble", "args": {"text": "帮你整理一下 TODO"}},
        {"tool": "press_keys", "args": {"keys": ["ctrl", "shift", "f"]}},
        {"tool": "type_text", "args": {"text": "TODO"}},
        {"tool": "press_keys", "args": {"keys": ["enter"]}},
    ],
    "summarize_page": [
        {"tool": "bubble", "args": {"text": "让我总结一下这个页面"}},
        {"tool": "press_keys", "args": {"keys": ["ctrl", "l"]}},
        {"tool": "press_keys", "args": {"keys": ["ctrl", "c"]}},
    ],
    "extract_table": [
        {"tool": "bubble", "args": {"text": "正在提取表格..."}},
    ],
    "today_schedule": [
        {"tool": "open_app", "args": {"name": "outlook"}},
    ],
    "chat": [
        {"tool": "bubble", "args": {"text": "你好呀！今天过得怎么样？"}},
    ],
    "take_screenshot": [
        {"tool": "press_keys", "args": {"keys": ["win", "shift", "s"]}},
        {"tool": "bubble", "args": {"text": "截好啦！"}},
    ],
    "open_notepad": [
        {"tool": "open_app", "args": {"name": "notepad"}},
    ],
    "open_terminal": [
        {"tool": "press_keys", "args": {"keys": ["ctrl", "`"]}},
    ],
    "list_files": [
        {"tool": "press_keys", "args": {"keys": ["ctrl", "`"]}},
        {"tool": "type_text", "args": {"text": "ls"}},
        {"tool": "press_keys", "args": {"keys": ["enter"]}},
    ],
}


async def plan(intent_id: str, intent_label: str, ctx: dict, config: dict) -> Optional[list[dict]]:
    if not config.get("llm_enabled", True):
        macro = MACROS.get(intent_id)
        if macro:
            logger.info("Using macro for %s", intent_id)
            return [dict(step) for step in macro]
        logger.warning("No macro found for %s", intent_id)
        return None

    url = f"{config.get('llm_base_url', 'https://api.openai.com/v1').rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {config.get('llm_api_key', '')}",
        "Content-Type": "application/json",
    }
    user_msg = json.dumps(
        {"intent": intent_label, "context": ctx}, ensure_ascii=False
    )
    payload = {
        "model": config.get("llm_model", "gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.3,
        "max_tokens": 500,
    }
    timeout = config.get("llm_planner_timeout_s", 5.0)

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        logger.warning("LLM planner request failed: %s, falling back to macro", e)
        return _fallback_macro(intent_id)

    result = _parse_plan(text)
    if result is None:
        return _fallback_macro(intent_id)
    return result


def _parse_plan(text: str) -> Optional[list[dict]]:
    try:
        arr = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", text, re.DOTALL)
        if not m:
            return None
        try:
            arr = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None

    if not isinstance(arr, list):
        return None

    valid_tools = {
        "move_cursor", "click_at", "type_text", "press_keys",
        "open_app", "wait", "bubble",
    }
    cleaned = []
    for item in arr[:5]:
        if not isinstance(item, dict):
            continue
        tool = item.get("tool", "")
        args = item.get("args", {})
        if tool not in valid_tools or not isinstance(args, dict):
            continue
        cleaned.append({"tool": tool, "args": args})
    return cleaned or None


def _fallback_macro(intent_id: str) -> Optional[list[dict]]:
    macro = MACROS.get(intent_id)
    if macro:
        logger.info("Falling back to macro for %s", intent_id)
        return [dict(step) for step in macro]
    return None