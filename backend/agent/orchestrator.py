"""Orchestrator — 整个桌面 Agent 的状态机中枢。

状态: DORMANT → WAKING → MENU → PLANNING → EXECUTING → DONE/ERROR → DORMANT

事件源两路:
  - 手势(鼠标/摄像头)  →  on_gesture_event(event)
  - 宠物窗口 WS 消息     →  on_ws_message(msg)
"""

from __future__ import annotations
import asyncio
import time
from datetime import datetime
from typing import Optional, TYPE_CHECKING
from utils.logger import get_logger
from agent import quick_options, llm_options, planner, executor

if TYPE_CHECKING:
    from persona.manager import PersonaManager
    from memory.store import MemoryStore
    from providers.base import LLMProvider

logger = get_logger("orchestrator")

STATES = {"DORMANT", "WAKING", "MENU", "PLANNING", "EXECUTING", "DONE", "ERROR"}


class Orchestrator:
    def __init__(
        self,
        ws_send,            # callable: async (dict) -> None
        config: dict,
        *,
        persona_mgr: "PersonaManager",
        memory: "MemoryStore",
        provider: "LLMProvider",
        session_id: int,
    ):
        self.ws_send = ws_send
        self.config = config
        self.persona_mgr = persona_mgr
        self.memory = memory
        self.provider = provider
        self.session_id = session_id

        self.state: str = "DORMANT"
        self.hit_area: Optional[dict] = None
        self.pending_options: list[dict] = []
        self._last_cursor_ts: float = 0.0
        self._interrupt_event: asyncio.Event = asyncio.Event()
        self._menu_timeout_task: Optional[asyncio.Task] = None
        self._done_timeout_task: Optional[asyncio.Task] = None
        self._planning_task: Optional[asyncio.Task] = None

    # ================================================================
    # 事件入口
    # ================================================================

    async def on_gesture_event(self, event) -> None:
        self._last_cursor_ts = time.time()

        if event.type == "move":
            if self.state in ("MENU", "WAKING", "PLANNING", "EXECUTING"):
                await self.ws_send({"type": "cursor", "x": event.x, "y": event.y})
            return

        if event.type == "click":
            await self._handle_click(event.x, event.y)

    async def on_ws_message(self, msg: dict) -> None:
        mtype = msg.get("type")
        if mtype == "hit_area":
            self.hit_area = msg
            return
        if mtype == "ready":
            logger.info("Frontend ready")
            await self.set_state("DORMANT")
            return
        if mtype == "menu_selected":
            await self._on_menu_selected(msg.get("optionId", ""), msg.get("label", ""))
            return
        if mtype == "menu_cancelled":
            await self._cancel_menu()
            return
        if mtype == "interrupt":
            await self.interrupt()
            return

    # ================================================================
    # 状态机逻辑
    # ================================================================

    async def _handle_click(self, x: int, y: int) -> None:
        in_hit_area = self._in_hit_area(x, y)

        if self.state == "DORMANT":
            if in_hit_area:
                await self.wake()
            return

        if self.state == "MENU":
            if in_hit_area:
                await self._cancel_menu()
            else:
                await self.ws_send({"type": "click", "x": x, "y": y})
            return

        if self.state in ("EXECUTING", "PLANNING"):
            if in_hit_area:
                await self.interrupt()

    def _in_hit_area(self, x: int, y: int) -> bool:
        if not self.hit_area:
            return False
        r = self.hit_area.get("rect", self.hit_area)
        hx = r.get("x", 0); hy = r.get("y", 0)
        hw = r.get("w", 0); hh = r.get("h", 0)
        return hx <= x <= hx + hw and hy <= y <= hy + hh

    async def set_state(self, new_state: str) -> None:
        if new_state not in STATES:
            logger.error("Invalid state: %s", new_state); return
        old = self.state
        self.state = new_state
        if old != new_state:
            logger.info("State: %s -> %s", old, new_state)
        await self.ws_send({"type": "state", "value": new_state})

    async def wake(self) -> None:
        await self._clear_timeouts()
        await self.set_state("WAKING")

        persona = self.persona_mgr.current
        ctx = self._build_context()
        self.pending_options = quick_options.generate(ctx)
        await self.ws_send({"type": "menu", "source": "quick", "options": self.pending_options})
        await self.set_state("MENU")

        self._menu_timeout_task = asyncio.create_task(
            self._menu_timeout(self.config.get("menu_timeout_s", 10))
        )
        asyncio.create_task(self._load_llm_options(ctx, persona))

    async def _load_llm_options(self, ctx: dict, persona) -> None:
        timeout = self.config.get("llm_options_timeout_s", 3.0)
        try:
            opts = await llm_options.generate(
                ctx, provider=self.provider, persona=persona, config=self.config, timeout=timeout
            )
            if opts and self.state == "MENU":
                self.pending_options = opts
                await self.ws_send({"type": "menu", "source": "llm", "options": opts})
        except Exception as e:
            logger.warning("LLM options failed: %s", e)

    async def _menu_timeout(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        if self.state == "MENU":
            await self._cancel_menu()

    async def _cancel_menu(self) -> None:
        await self._clear_timeouts()
        if self.state == "MENU":
            await self.set_state("DORMANT")

    async def _on_menu_selected(self, option_id: str, label: str) -> None:
        await self._clear_timeouts()
        if self.state != "MENU":
            return

        # 记忆:用户点了什么
        self.memory.add_message(
            self.session_id, "user",
            f"[select] {option_id}: {label}",
        )

        await self.set_state("PLANNING")
        await self.ws_send({"type": "bubble", "text": f"好的,让我{label}..."})

        persona = self.persona_mgr.current
        ctx = self._build_context()

        async def _plan_and_execute():
            plan_result = None
            try:
                plan_result = await planner.plan(
                    option_id, label, ctx,
                    provider=self.provider, persona=persona, config=self.config,
                )
            except Exception as e:
                logger.error("Planner crashed: %s", e)

            if plan_result is None:
                await self.ws_send({"type": "error", "message": "规划失败"})
                await self.set_state("DORMANT"); return

            if self._interrupt_event.is_set():
                self._interrupt_event.clear()
                await self.set_state("DORMANT"); return

            # 记忆:规划结果
            self.memory.add_message(
                self.session_id, "assistant",
                f"[plan] {len(plan_result)} steps",
            )

            await self.set_state("EXECUTING")
            success = await executor.execute(
                plan_result, self.ws_send, self.config, stop_event=self._interrupt_event
            )

            if self._interrupt_event.is_set():
                self._interrupt_event.clear()
                await self.set_state("DORMANT"); return

            if success:
                await self.set_state("DONE")
                await self.ws_send({"type": "bubble", "text": "搞定啦!"})
                await self._schedule_done_timeout()
            else:
                await self.set_state("ERROR")
                await self._schedule_error_timeout()

        self._planning_task = asyncio.create_task(_plan_and_execute())

    async def interrupt(self) -> None:
        logger.info("Interrupt requested")
        self._interrupt_event.set()
        await self._clear_timeouts()
        await self.ws_send({"type": "bubble", "text": "好,停一下"})
        await self.set_state("DORMANT")

    async def _schedule_done_timeout(self) -> None:
        ms = self.config.get("done_display_ms", 1500)
        self._done_timeout_task = asyncio.create_task(self._sleep_and_set(ms, "DORMANT"))

    async def _schedule_error_timeout(self) -> None:
        ms = self.config.get("error_display_ms", 2000)
        self._done_timeout_task = asyncio.create_task(self._sleep_and_set(ms, "DORMANT"))

    async def _sleep_and_set(self, ms: int, state: str) -> None:
        await asyncio.sleep(ms / 1000.0)
        if self.state in ("DONE", "ERROR"):
            await self.set_state(state)

    async def _clear_timeouts(self) -> None:
        for task in (self._menu_timeout_task, self._done_timeout_task):
            if task and not task.done():
                task.cancel()
        self._menu_timeout_task = None
        self._done_timeout_task = None

    # ================================================================
    # Context / utils
    # ================================================================

    def _build_context(self) -> dict:
        active_window = ""
        try:
            import pygetwindow
            win = pygetwindow.getActiveWindow()
            if win: active_window = win.title
        except Exception:
            pass

        cursor_pos = (0, 0)
        try:
            import pyautogui
            cursor_pos = pyautogui.position()
        except Exception:
            pass

        # 注入记忆摘要(如果有)
        summary = self.memory.get_summary(self.persona_mgr.current.id) or ""

        return {
            "active_window": active_window or "",
            "time": datetime.now().strftime("%H:%M"),
            "cursor": {"x": cursor_pos.x, "y": cursor_pos.y},
            "recent_actions": [],
            "persona": self.persona_mgr.current.name,
            "summary": summary,
        }
