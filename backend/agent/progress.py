"""任务进度跟踪(内存态,供桌宠「任务进度」窗口轮询)。"""
from __future__ import annotations

import copy
import threading
import time
from typing import Any

_LOCK = threading.Lock()
_CURRENT: dict | None = None
_HISTORY: list[dict] = []
_MAX_HISTORY = 5


def _now() -> float:
    return time.time()


def _preview(value: Any, limit: int = 300) -> str:
    try:
        if isinstance(value, str):
            s = value
        else:
            import json
            s = json.dumps(value, ensure_ascii=False)
    except Exception:
        s = str(value)
    s = s.replace("\n", " ").strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def start_task(title: str, plan: list[dict]) -> dict:
    """开始一个新任务:按计划步骤初始化进度。"""
    global _CURRENT
    now = _now()
    steps = []
    for i, step in enumerate(plan or []):
        steps.append({
            "index": i,
            "tool": str(step.get("tool", "") or ""),
            "args": step.get("args", {}) if isinstance(step.get("args"), dict) else {},
            "args_preview": _preview(step.get("args", {}), 180),
            "status": "pending",       # pending / running / done / failed / skipped
            "started_at": None,
            "finished_at": None,
            "result_preview": "",
            "error": "",
        })
    task = {
        "id": f"{int(now * 1000)}",
        "title": (title or "未命名任务")[:120],
        "status": "running",
        "created_at": now,
        "updated_at": now,
        "steps": steps,
        "summary": "",
    }
    with _LOCK:
        _CURRENT = task
        return copy.deepcopy(task)


def _find_step(task: dict, index: int) -> dict | None:
    for s in task.get("steps", []):
        if s.get("index") == index:
            return s
    return None


def mark_running(index: int, tool_name: str | None = None, args: dict | None = None) -> None:
    with _LOCK:
        task = _CURRENT
        if not task:
            return
        step = _find_step(task, index)
        if step is None:
            return
        if tool_name:
            step["tool"] = tool_name
        if args is not None:
            step["args"] = args
            step["args_preview"] = _preview(args, 180)
        step["status"] = "running"
        step["started_at"] = _now()
        task["updated_at"] = _now()


def mark_done(index: int, result: Any) -> None:
    with _LOCK:
        task = _CURRENT
        if not task:
            return
        step = _find_step(task, index)
        if step is None:
            return
        failed = False
        err = ""
        if result is False:
            failed, err = True, "工具返回失败"
        elif isinstance(result, dict) and result.get("ok") is False:
            failed, err = True, str(result.get("error") or "执行失败")
        step["status"] = "failed" if failed else "done"
        step["error"] = err
        step["result_preview"] = _preview(result, 260)
        step["finished_at"] = _now()
        task["updated_at"] = _now()


def finish_task(status: str = "completed", summary: str = "") -> None:
    """结束当前任务:标记状态并保留为最新展示任务,同时记录到历史。"""
    global _CURRENT
    with _LOCK:
        task = _CURRENT
        if not task:
            return
        for s in task.get("steps", []):
            if s.get("status") in ("pending", "running"):
                s["status"] = "skipped"
        task["status"] = status
        task["summary"] = _preview(summary, 500)
        task["updated_at"] = _now()
        _HISTORY.insert(0, copy.deepcopy(task))
        del _HISTORY[_MAX_HISTORY:]
        _CURRENT = task


def get_state() -> dict:
    with _LOCK:
        return {
            "current": copy.deepcopy(_CURRENT) if _CURRENT else None,
            "history": copy.deepcopy(_HISTORY),
            "server_time": _now(),
        }
