import asyncio
import subprocess
import pyautogui
from utils.logger import get_logger

logger = get_logger("tools")


async def tool_move_cursor(args: dict) -> bool:
    x = int(args.get("x", 0))
    y = int(args.get("y", 0))
    pyautogui.moveTo(x, y, duration=0.2)
    return True


async def tool_click_at(args: dict) -> bool:
    x = int(args.get("x", 0))
    y = int(args.get("y", 0))
    pyautogui.click(x, y)
    return True


async def tool_type_text(args: dict) -> bool:
    text = str(args.get("text", ""))
    pyautogui.typewrite(text, interval=0.02)
    return True


async def tool_press_keys(args: dict) -> bool:
    keys = args.get("keys", [])
    if not isinstance(keys, list) or not keys:
        return False
    pyautogui.hotkey(*[str(k) for k in keys])
    return True


async def tool_open_app(args: dict) -> bool:
    name = str(args.get("name", ""))
    if not name:
        return False
    try:
        subprocess.Popen([name], shell=True)
        return True
    except Exception as e:
        logger.error("open_app failed: %s", e)
        return False


async def tool_wait(args: dict) -> bool:
    ms = int(args.get("ms", 0))
    await asyncio.sleep(ms / 1000.0)
    return True


async def tool_bubble(args: dict, ws=None) -> bool:
    text = str(args.get("text", ""))
    if ws:
        await ws.send({"type": "bubble", "text": text})
    return True


TOOL_MAP = {
    "move_cursor": tool_move_cursor,
    "click_at": tool_click_at,
    "type_text": tool_type_text,
    "press_keys": tool_press_keys,
    "open_app": tool_open_app,
    "wait": tool_wait,
}


async def run_tool(name: str, args: dict, ws=None) -> bool:
    if name == "bubble":
        return await tool_bubble(args, ws=ws)
    fn = TOOL_MAP.get(name)
    if not fn:
        logger.error("Unknown tool: %s", name)
        return False
    return await fn(args)