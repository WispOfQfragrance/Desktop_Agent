"""Executor — 顺序执行 planner 产出的 tool steps。

现在 ws 参数是 ws_send callable,不再是 WSServer 对象。
"""

from __future__ import annotations
import asyncio
from typing import Optional, Callable, Awaitable
from utils.logger import get_logger
from agent import tools

logger = get_logger("executor")

SendFn = Callable[[dict], Awaitable[None]]


async def execute(
    plan: list[dict],
    ws_send: SendFn,
    config: dict,
    stop_event: Optional[asyncio.Event] = None,
) -> bool:
    confirm_enabled = config.get("confirm_enabled", False)
    confirm_tools = set(config.get("confirm_tools", []))
    step_interval = config.get("step_interval_ms", 350) / 1000.0

    for i, step in enumerate(plan):
        if stop_event and stop_event.is_set():
            logger.info("Execution interrupted at step %d", i + 1)
            return False

        await ws_send({
            "type": "step",
            "index": i + 1,
            "total": len(plan),
            "label": step["tool"],
        })

        tool_name = step["tool"]
        tool_args = step.get("args", {})

        if confirm_enabled and tool_name in confirm_tools:
            logger.info("Confirm tool %s (MVP: skip)", tool_name)

        try:
            ok = await tools.run_tool(tool_name, tool_args, ws_send=ws_send)
        except Exception as e:
            logger.error("Tool %s failed: %s", tool_name, e)
            await ws_send({"type": "error", "message": f"工具 {tool_name} 执行失败: {e}"})
            return False

        if not ok:
            await ws_send({"type": "error", "message": f"工具 {tool_name} 返回失败"})
            return False

        await asyncio.sleep(step_interval)

    return True
