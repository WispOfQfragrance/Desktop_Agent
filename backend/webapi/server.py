"""FastAPI app — 一个 ASGI 同时提供 REST 和 WebSocket,替换原来的独立 websockets.server。

端点:
  REST:
    GET    /api/status              — 运行状态(persona, state, ws_connected)
    GET    /api/config              — 整个 config
    PUT    /api/config              — 覆盖整个 config(合并)
    GET    /api/config/{key}        — 读单个 key(支持点号,如 llm.model)
    PUT    /api/config/{key}        — 写单个 key
    GET    /api/persona             — 全部 Persona
    GET    /api/persona/current     — 当前 Persona
    PUT    /api/persona/current     — 切换 Persona(body: {id: "..."})
    POST   /api/persona             — 新增用户 Persona
    PUT    /api/persona/{id}        — 修改
    DELETE /api/persona/{id}        — 删除
    POST   /api/chat                — 发一条用户消息,LLM 回复,存 memory
    GET    /api/chat/history        — 当前 session 最近 N 条消息
    DELETE /api/chat/history        — 清空当前 session,开新 session
  WebSocket:
    WS     /ws                      — 宠物窗口订阅(/orchestrator 消息走这)
"""

from __future__ import annotations
import asyncio
import json
import copy
from pathlib import Path
from typing import Optional, TYPE_CHECKING

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
import uvicorn

from utils.logger import get_logger
from persona.manager import PersonaManager
from memory.store import MemoryStore
from agent.tools import TOOL_DESCRIPTIONS

if TYPE_CHECKING:
    from providers.base import LLMProvider

logger = get_logger("http")


# ============== Tool Call 辅助 ==============


def _build_tools_prompt(names: list[str]) -> str:
    tools = []
    for n in names:
        if n in TOOL_DESCRIPTIONS:
            tools.append(f"  - {n}: {TOOL_DESCRIPTIONS[n]}")
    tools_text = "\n".join(tools)

    return f"""=== 重要:你是一个可以操作电脑的 AI Agent ===

你拥有以下工具可以**真正地**帮用户操作电脑(截图、读写文件、执行命令等):
{tools_text}

【判断规则 — 必须严格遵守】
✅ 如果用户让你"帮我做"某件具体的事(截图、写文件、删文件、列目录、运行程序、移动鼠标、输入文字等),**必须调用工具**,不要空说"好的我来帮你"然后什么都不做。
❌ 如果只是闲聊或解释概念,不用工具,直接自然语言回复。

【调用格式】
**只输出一个 JSON 数组**,不要任何前后缀文字、不要 markdown 代码块、不要解释。
格式: [{{"tool": "工具名", "args": {{...}}}}]
一次可以调多个。

【正确示例】
用户:帮我截个图放到桌面
你: [{{"tool": "take_screenshot", "args": {{}}}}]

用户:列一下 D:\\ 有什么
你: [{{"tool": "list_files", "args": {{"path": "D:\\\\"}}}}]

用户:在桌面创建 hello.txt,内容是 hi
你: [{{"tool": "write_file", "args": {{"path": "C:/Users/Administrator/Desktop/hello.txt", "content": "hi"}}}}]

【错误示例 — 禁止这样说】
❌ "好的我来帮你截图!"(不说 JSON,没调工具)
❌ ```json ...```(加代码块)
❌ 前面加"我来帮你看看"再附 JSON
"""


def _parse_tool_calls(text: str) -> list[dict] | None:
    """尝试从 LLM 回复里解析 JSON 数组 tool calls。
    接受多种格式:纯 JSON / ```json``` / 带前后缀文字(找 [ ... ])。
    """
    import re as _re
    import json as _json

    # 尝试直接解析
    try:
        obj = _json.loads(text.strip())
        if isinstance(obj, list) and all("tool" in x for x in obj):
            return obj
    except Exception:
        pass

    # 从 markdown 代码块里提取
    m = _re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, _re.DOTALL)
    if m:
        try:
            obj = _json.loads(m.group(1))
            if isinstance(obj, list) and all("tool" in x for x in obj):
                return obj
        except Exception:
            pass

    # 从自然语言里找第一段 [ ... ] JSON 数组
    m = _re.search(r"\[(\s*\{[^]]*\}\s*(?:,\s*\{[^]]*\}\s*)*)\]", text, _re.DOTALL)
    if m:
        try:
            obj = _json.loads("[" + m.group(1) + "]")
            if isinstance(obj, list) and all("tool" in x for x in obj):
                return obj
        except Exception:
            pass

    return None


def _context_messages(msgs: list[dict], max_tool_chars: int = 600) -> list[dict]:
    """把数据库里的历史消息整理成 LLM 上下文。

    - user/assistant 原文保留(跳过执行过程占位、以及历史里伪造的“[工具 ...]”日志)
    - tool 记录汇总成一条 system 日志,不要伪装成 assistant 发言,否则模型会模仿并幻觉自己执行过工具
    - 合并连续的 assistant 消息
    """
    out: list[dict] = []
    tool_lines: list[str] = []
    for m in msgs:
        role = m.get("role")
        content = (m.get("content", "") or "").strip()
        if role in ("user", "assistant"):
            if role == "user" and content.startswith("[select]"):
                continue
            if role == "assistant":
                if content.startswith("(执行: ") or content.startswith("[plan]") or content.startswith("[工具 "):
                    continue
            out.append({"role": role, "content": content[:2000]})
        elif role == "tool":
            try:
                obj = json.loads(content)
                tool = obj.get("tool", "")
                res = json.dumps(obj.get("result"), ensure_ascii=False)
            except Exception:
                tool, res = "", content
            tool_lines.append(f"- {tool}: {res[:max_tool_chars]}")
    merged: list[dict] = []
    for m in out:
        if merged and merged[-1]["role"] == "assistant" and m["role"] == "assistant":
            merged[-1]["content"] += "\n" + m["content"]
        else:
            merged.append(dict(m))
    if tool_lines:
        merged.insert(0, {
            "role": "system",
            "content": (
                "[历史工具执行记录（系统日志,不是助手发言,仅供参考;不要照抄或伪造此类日志）]\n"
                + "\n".join(tool_lines[-8:])
            ),
        })
    return merged


# ---------- Pydantic ----------

class ConfigUpdate(BaseModel):
    data: dict


class PersonaSwitch(BaseModel):
    id: str


class PersonaCreate(BaseModel):
    id: str
    name: str
    seed: list[dict] = []
    avatar: Optional[str] = None
    language: str = "zh"
    plan_style: Optional[str] = None
    options_style: Optional[str] = None
    tools_extra: list[str] = []
    personality: str = ""
    likes: str = ""
    speaking_style: str = ""
    catchphrase: str = ""
    background: str = ""


class PersonaProfile(BaseModel):
    name: str = ""
    personality: str = ""
    likes: str = ""
    speaking_style: str = ""
    catchphrase: str = ""
    background: str = ""


class ChatRequest(BaseModel):
    text: str
    timeout: Optional[float] = None   # 秒


class ToolRequest(BaseModel):
    tool: str
    args: dict = {}


class Live2DSwitchRequest(BaseModel):
    folder: str = ""
    name: str = ""


class ReviewDecisionRequest(BaseModel):
    index: int
    accept: bool = True


# ---------- App ----------

def make_app(
    config_ref: dict,
    persona_mgr: PersonaManager,
    memory: MemoryStore,
    state_ref: dict,
    provider: "LLMProvider",
    on_config_change: Optional[callable] = None,
    console_dir: Optional[Path] = None,
) -> FastAPI:
    """工厂:依赖都从外面注入,不做全局单例。"""

    app = FastAPI(title="MyAgent Backend", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 静态:console/ 目录挂到 /static/
    if console_dir and Path(console_dir).exists():
        app.mount("/static", StaticFiles(directory=str(console_dir)), name="static")
        logger.info("Serving static files from %s at /static/", console_dir)

    # Live2D 模型资源:/live2d-model/<目录名>/<文件路径>
    # 动态读取 Desktop_Agent 下所有含 *.model3.json 的模型目录,支持运行时切换皮肤
    @app.get("/live2d-model/{folder}/{file_path:path}")
    async def live2d_model_asset(folder: str, file_path: str):
        root_dir = Path(__file__).resolve().parent.parent.parent.resolve()
        target_dir = (root_dir / folder).resolve()
        try:
            target_dir.relative_to(root_dir)
        except ValueError:
            raise HTTPException(status_code=404, detail="Model not found")
        if not target_dir.is_dir() or not any(target_dir.glob("*.model3.json")):
            raise HTTPException(status_code=404, detail="Model not found")
        file_path = file_path.replace("\\", "/")
        target_file = (target_dir / file_path).resolve()
        try:
            target_file.relative_to(target_dir)
        except ValueError:
            raise HTTPException(status_code=404, detail="File not found")
        if not target_file.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(str(target_file))

    try:
        from agent.live2d import discover_models
        _models = discover_models()
        logger.info("Live2D models available: %s", [m["folder"] for m in _models])
    except Exception as e:
        logger.warning("Scan Live2D models failed: %s", e)

    # ------- WebSocket state -------
    ws_lock = asyncio.Lock()
    ws_clients: set[WebSocket] = set()
    bg_tasks: set[asyncio.Task] = set()

    async def ws_send(msg: dict) -> None:
        if not ws_clients:
            return
        data = json.dumps(msg, ensure_ascii=False)
        async with ws_lock:
            dead = []
            for ws in ws_clients:
                try:
                    await ws.send_text(data)
                except Exception as e:
                    logger.warning("WS send failed: %s", e)
                    dead.append(ws)
            for ws in dead:
                ws_clients.discard(ws)

    app.state.ws_send = ws_send
    app.state.ws_clients = ws_clients
    app.state.ws_lock = ws_lock

    # ========== REST ==========

    @app.get("/api/status")
    async def status():
        return {
            "persona": {
                "id": persona_mgr.current.id,
                "name": persona_mgr.current.name,
            },
            "orchestrator_state": state_ref.get("state", "DORMANT"),
            "ws_connected": len(ws_clients) > 0,
            "ws_clients": len(ws_clients),
        }

    # ---------- Live2D 皮肤 ----------

    @app.get("/api/live2d/models")
    async def live2d_models():
        from agent import live2d as live2d_mod
        models = live2d_mod.discover_models()
        cur = live2d_mod.current_model(models)
        return {
            "current": cur["folder"] if cur else "",
            "models": [
                {"name": m["name"], "folder": m["folder"], "model_file": m["model_file"]}
                for m in models
            ],
        }

    @app.post("/api/live2d/switch")
    async def live2d_switch(req: Live2DSwitchRequest):
        from agent import live2d as live2d_mod
        res = live2d_mod.switch_model(req.name or req.folder)
        if not res.get("ok"):
            raise HTTPException(status_code=400, detail=res.get("error", "切换 Live2D 皮肤失败"))
        return res

    # ---------- 串口控制 ----------

    @app.get("/api/serial/status")
    async def serial_status():
        from agent import serial_control as serial_mod
        return serial_mod.get_status()

    # ---------- 任务进度 ----------

    @app.get("/api/progress")
    async def get_progress():
        from agent import progress as progress_mod
        return progress_mod.get_state()

    # ---------- 文件修改评审 ----------

    @app.get("/api/reviews")
    async def get_reviews():
        from agent import reviews as reviews_mod
        return {"reviews": reviews_mod.list_pending()}

    @app.get("/api/reviews/{rid}")
    async def get_review_detail(rid: str):
        from agent import reviews as reviews_mod
        rec = reviews_mod.get_review(rid)
        if rec is None:
            raise HTTPException(status_code=404, detail="评审记录不存在")
        return rec

    @app.post("/api/reviews/{rid}/decision")
    async def review_decision(rid: str, req: ReviewDecisionRequest):
        from agent import reviews as reviews_mod
        rec = reviews_mod.decide(rid, int(req.index), bool(req.accept))
        if rec is None:
            raise HTTPException(status_code=404, detail="评审记录不存在")
        return rec

    @app.post("/api/reviews/{rid}/accept_all")
    async def review_accept_all(rid: str):
        from agent import reviews as reviews_mod
        rec = reviews_mod.accept_all(rid)
        if rec is None:
            raise HTTPException(status_code=404, detail="评审记录不存在")
        return rec

    @app.get("/api/config")
    async def get_config():
        return copy.deepcopy(config_ref)

    @app.put("/api/config")
    async def put_config(update: ConfigUpdate):
        _deep_merge(config_ref, update.data)
        if on_config_change:
            on_config_change()
        return {"ok": True}

    @app.get("/api/config/{key:path}")
    async def get_config_key(key: str):
        val = _dig_get(config_ref, key.split("."))
        if val is _MISSING:
            raise HTTPException(status_code=404, detail=f"Key {key} not found")
        return {"key": key, "value": val}

    @app.put("/api/config/{key:path}")
    async def put_config_key(key: str, body: dict):
        value = body.get("value")
        _dig_set(config_ref, key.split("."), value)
        if on_config_change:
            on_config_change()
        return {"ok": True, "key": key}

    @app.get("/api/persona")
    async def list_personas():
        return [p.to_dict() for p in persona_mgr.all()]

    @app.get("/api/persona/current")
    async def current_persona():
        return persona_mgr.current.to_dict()

    @app.put("/api/persona/current")
    async def switch_persona(req: PersonaSwitch):
        ok = persona_mgr.switch(req.id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Persona {req.id} not found")
        sid = memory.open_session(persona_mgr.current.id)
        state_ref["session_id"] = sid
        return {"ok": True, "current": persona_mgr.current.to_dict()}

    @app.put("/api/persona/profile")
    async def update_profile(req: PersonaProfile):
        if not any([
            req.name.strip(), req.personality.strip(), req.likes.strip(),
            req.speaking_style.strip(), req.catchphrase.strip(), req.background.strip(),
        ]):
            raise HTTPException(status_code=400, detail="请至少填写一项角色设定")
        p = persona_mgr.set_current_profile(
            name=req.name,
            personality=req.personality,
            likes=req.likes,
            speaking_style=req.speaking_style,
            catchphrase=req.catchphrase,
            background=req.background,
        )
        return p.to_dict()

    @app.post("/api/persona")
    async def create_persona(req: PersonaCreate):
        from persona.schema import Persona
        p = Persona(
            id=req.id,
            name=req.name,
            seed=req.seed,
            avatar=req.avatar,
            language=req.language,
            plan_style=req.plan_style,
            options_style=req.options_style,
            tools_extra=req.tools_extra,
            meta={"custom": True},
            personality=req.personality,
            likes=req.likes,
            speaking_style=req.speaking_style,
            catchphrase=req.catchphrase,
            background=req.background,
        )
        ok = persona_mgr.add(p)
        if not ok:
            raise HTTPException(status_code=400, detail=f"ID {req.id} already taken or builtin")
        return p.to_dict()

    @app.put("/api/persona/{pid}")
    async def update_persona(pid: str, req: PersonaCreate):
        from persona.schema import Persona
        p = Persona(
            id=pid,
            name=req.name,
            seed=req.seed,
            avatar=req.avatar,
            language=req.language,
            plan_style=req.plan_style,
            options_style=req.options_style,
            tools_extra=req.tools_extra,
            meta={"custom": True},
            personality=req.personality,
            likes=req.likes,
            speaking_style=req.speaking_style,
            catchphrase=req.catchphrase,
            background=req.background,
        )
        ok = persona_mgr.update(p)
        if not ok:
            raise HTTPException(status_code=400, detail=f"Cannot update {pid} (not user-owned)")
        return p.to_dict()

    @app.delete("/api/persona/{pid}")
    async def delete_persona(pid: str):
        ok = persona_mgr.delete(pid)
        if not ok:
            raise HTTPException(status_code=400, detail=f"Cannot delete {pid}")
        return {"ok": True}

    # ---------- Chat (Plan-Execute-Summarize) ----------

    @app.post("/api/chat")
    async def chat(req: ChatRequest):
        """三阶段:Plan → Execute → Summarize。"""
        if not req.text.strip():
            raise HTTPException(status_code=400, detail="Empty text")

        from agent.tools import run_tool, tool_names
        from agent.planner import make_plan

        persona = persona_mgr.current
        sid = state_ref.get("session_id")
        if sid is None:
            sid = memory.open_session(persona.id)
            state_ref["session_id"] = sid

        memory.add_message(sid, "user", req.text)
        print(f"\n====== CHAT ======", flush=True)
        print(f"[USER] {req.text}", flush=True)

        # 构建基础 messages(Persona + memory 摘要 + 最近对话)
        messages: list[dict] = []
        for item in persona.messages():
            messages.append({"role": item["role"], "content": item["content"]})
        summary = memory.get_summary(persona.id)
        if summary:
            messages.append({"role": "system", "content": f"[记忆摘要]\n{summary}"})
        recent = memory.recent_messages(sid, limit=24)
        messages.extend(_context_messages(recent))

        timeout = req.timeout or config_ref.get("llm_chat_timeout_s", 15.0)

        # ===== 阶段 A:Plan =====
        req_lower = req.text.lower()
        need_plan = any(kw in req_lower for kw in [
            "帮我", "帮个忙", "请帮", "帮我把", "帮我找", "帮我查",
            "截图", "截一下", "截个图", "截个屏", "截屏",
            "搜索", "搜一下", "查找", "找一下", "找出", "看看有什么",
            "创建", "新建", "写一个", "生成", "做一个", "创建一个",
            "删除", "删掉", "清理", "清空", "移除",
            "运行", "执行", "打开", "启动", "跑一下",
            "列一下", "列目录", "查看目录", "看看目录", "看看文件夹",
            "下载", "复制", "拷贝", "移动", "重命名",
            "找图片", "找文件", "找文档", "找视频", "找音乐",
            "写文件", "改文件", "编辑文件", "修改文件",
            "列出来", "给我看看", "展示", "显示",
            "读一下", "读取", "查看内容",
            "安装", "配置", "设置", "实现", "修复", "验收", "验证", "检查", "部署",
            "再试", "重新", "没实现", "没有实现",
            # 新能力触发词
            "文档", "word", "docx", "ppt", "幻灯", "演示", "报告", "方案",
            "代码", "脚本", "编程", "程序",
            "服务器", "网站", "网页", "前端", "后端", "python", "html", "css", "javascript", "项目",
            "摄像头", "拍照", "拍一张", "拍张", "看看周围", "看看我", "环境",
            "识别图片", "图片里", "截图里", "分析图片", "描述图片",
            "音量", "静音", "媒体", "播放", "暂停", "下一首", "上一首",
            "剪贴板", "复制", "粘贴", "窗口", "网页", "打开网址", "打开链接", "锁屏",
            # 浏览器
            "b站", "bilibili", "浏览器", "登录", "网站", "访问", "页面", "刷新",
            "点击", "输入框", "搜索框", "知乎", "微博", "抖音", "淘宝",
            # Live2D 皮肤
            "皮肤", "装扮", "换装", "造型", "形象", "live2d", "模型", "大肥鱼", "原神", "胡桃",
        ])

        plan = None
        plan_parse_failed = False
        if need_plan:
            logger.info("Planning for: %s", req.text[:60])
            # planner 也要看历史才能理解"那你搜一下"指的是 D:/Pictures
            plan_history = memory.recent_messages(sid, limit=24)
            try:
                plan = await make_plan(
                    req.text,
                    ctx={"session_id": sid, "recent_user": req.text},
                    provider=provider,
                    persona=persona,
                    config=config_ref,
                    history=plan_history,
                )
            except Exception as e:
                logger.error("Plan failed: %s", e)
                plan = None
            if plan:
                logger.info("Plan: %s steps", len(plan))
                print(f"[PLAN] {len(plan)} steps:", flush=True)
                for i, s in enumerate(plan):
                    print(f"  [{i+1}] {s['tool']} {s.get('args', '')}", flush=True)
                await ws_send({"type": "plan", "steps": plan})
            elif plan is None:
                plan_parse_failed = True
                logger.info("Plan parse failed, will reply with failure notice")
                print("[PLAN] None (parse failed)", flush=True)
            else:
                logger.info("Plan empty (no tools needed), falling back to direct chat")
                print("[PLAN] [] (direct chat)", flush=True)

        # ===== 阶段 B:Execute =====
        steps_executed = 0
        from agent import progress as progress_mod
        if plan:
            progress_mod.start_task(req.text, plan[:8])
            # 告诉 LLM 我们在执行 plan
            messages.append({
                "role": "assistant",
                "content": f"我理解你的需求了,开始分步执行。共 {len(plan)} 步。",
            })
            messages.append({
                "role": "user",
                "content": f"执行计划: {json.dumps(plan, ensure_ascii=False)}。请根据执行结果继续下一步或告诉我是否需要调整。",
            })

            for step_idx, step in enumerate(plan[:8]):  # 最多 8 步
                tool_name = step.get("tool", "")
                tool_args = step.get("args", {})
                if not tool_name:
                    continue

                logger.info("Execute [%d/%d]: %s %s", steps_executed + 1, len(plan), tool_name, tool_args)
                print(f"[EXEC {steps_executed+1}/{len(plan)}] {tool_name} {tool_args}", flush=True)
                progress_mod.mark_running(step_idx, tool_name, tool_args)
                await ws_send({
                    "type": "tool_call",
                    "tool": tool_name,
                    "args": tool_args,
                    "step": {"cur": steps_executed + 1, "total": len(plan)},
                })
                memory.add_message(sid, "assistant", f"(执行: {tool_name} {json.dumps(tool_args, ensure_ascii=False)})")

                result = await run_tool(tool_name, tool_args, ws_send=ws_send)
                progress_mod.mark_done(step_idx, result)
                print(f"[RESULT] {json.dumps(result, ensure_ascii=False)[:300]}", flush=True)
                memory.add_message(sid, "tool", json.dumps({
                    "tool": tool_name, "args": tool_args, "result": result,
                }, ensure_ascii=False))
                messages.append({
                    "role": "user",
                    "content": (
                        f"[系统记录的步骤执行结果 {steps_executed + 1}/{len(plan)}] "
                        f"{tool_name}: {json.dumps(result, ensure_ascii=False)[:1500]}"
                    ),
                })

                # 不再每步都问 LLM 是否继续:计划已生成,直接顺序执行所有步骤,
                # 避免额外 LLM 调用超时/失败导致后续步骤被 break 中断。
                steps_executed += 1

            logger.info("Plan executed: %d/%d steps", steps_executed, len(plan))

        # ===== 阶段 C:Summarize =====
        if plan_parse_failed:
            # 规划失败时不要走普通聊天,否则模型看到历史工具日志会伪造“已执行”的假象
            final_reply = (
                "抱歉,我这次没能生成可执行的计划(规划失败),所以没有创建或修改任何文件。"
                "请再试一次,或把需求说得更具体一些。"
            )
        else:
            # 把执行状态清楚告诉 LLM,防止它幻觉"自己没权限"
            if plan and steps_executed > 0:
                summary_prompt = (
                    f"请用简洁自然的中文总结一下刚才做了什么。"
                    f"【注意】你**拥有**文件系统访问权限,刚才的 {steps_executed}/{len(plan)} 步工具调用都已执行。"
                    "✅ 不要说'我没法访问电脑'、'没有权限'、'无法读取文件'这类话。"
                    "✅ 如果工具执行返回了 ok:true,请如实告诉用户结果。"
                    "❌ 不要道歉或说自己能力有限。"
                )
            else:
                summary_prompt = (
                    "请用简洁自然的中文回复用户。"
                    "【注意】本轮没有执行任何工具,不要声称你创建/修改了文件或操作了电脑,"
                    "也不要输出 [工具 ... 执行结果] 之类的伪造日志。"
                )
            messages.append({"role": "user", "content": summary_prompt})

            try:
                final_reply = await provider.chat(
                    messages, temperature=0.7,
                    max_tokens=config_ref.get("llm_chat_max_tokens", 600),
                    timeout=timeout,
                )
            except Exception as e:
                logger.error("Summarize LLM failed: %s", e)
                if steps_executed > 0:
                    final_reply = f"好的,已经执行了 {steps_executed} 步,过程中有错误,你可以再问我~"
                else:
                    final_reply = f"(回复失败: {e})"

        if plan:
            progress_mod.finish_task(
                "completed" if steps_executed > 0 else "failed",
                final_reply,
            )

        memory.add_message(sid, "assistant", final_reply)
        print(f"[FINAL] {final_reply[:200]}", flush=True)
        print(f"====== END CHAT ======\n", flush=True)
        await ws_send({
            "type": "chat", "role": "assistant", "text": final_reply,
            "persona": persona.id,
        })

        # 后台更新长期记忆摘要(不阻塞本次回复)
        async def _refresh_summary() -> None:
            try:
                hist = memory.recent_messages(sid, limit=30)
                convo = "\n".join(
                    f"{m['role']}: {(m.get('content') or '')[:500]}"
                    for m in hist if m["role"] in ("user", "assistant")
                )
                if not convo.strip():
                    return
                txt = await provider.chat(
                    [{"role": "user", "content": (
                        "请把下面的对话压缩成不超过 300 字的中文记忆摘要,"
                        "重点保留:用户身份/偏好、用户交代过的任务及进展(已完成/未完成)、"
                        "涉及的文件路径和结论。直接输出摘要正文:\n\n" + convo
                    )}],
                    temperature=0.3,
                    max_tokens=400,
                    timeout=20.0,
                )
                if txt and txt.strip():
                    memory.set_summary(persona.id, txt.strip())
                    logger.info("Memory summary updated for %s", persona.id)
            except Exception as e:
                logger.warning("Summary update failed: %s", e)

        task = asyncio.create_task(_refresh_summary())
        bg_tasks.add(task)
        task.add_done_callback(bg_tasks.discard)

        return {
            "reply": final_reply,
            "persona": {"id": persona.id, "name": persona.name},
            "plan_steps": len(plan) if plan else 0,
            "executed_steps": steps_executed,
        }

    @app.get("/api/chat/history")
    async def chat_history(limit: int = 30):
        sid = state_ref.get("session_id")
        if sid is None:
            return {"session_id": None, "messages": []}
        msgs = memory.recent_messages(sid, limit=limit)
        # 只给 user/assistant 前端用
        filtered = [
            {"role": m["role"], "content": m["content"], "created_at": m["created_at"]}
            for m in msgs if m["role"] in ("user", "assistant")
        ]
        return {"session_id": sid, "persona": persona_mgr.current.id, "messages": filtered}

    @app.delete("/api/chat/history")
    async def chat_clear():
        """开新 session(相当于清空对话)。"""
        persona = persona_mgr.current
        sid = memory.open_session(persona.id)
        state_ref["session_id"] = sid
        return {"ok": True, "session_id": sid}

    # ---------- Tool Direct(控制台用) ----------

    @app.get("/api/tools")
    async def list_tools():
        """列出所有可用工具(控制台 UI 渲染用)。"""
        from agent.tools import tool_names
        return {
            "tools": [
                {"name": n, "desc": TOOL_DESCRIPTIONS.get(n, "")}
                for n in tool_names()
            ]
        }

    @app.post("/api/tool")
    async def call_tool(req: ToolRequest):
        """直接执行工具,不经过 LLM。控制台用。"""
        from agent.tools import run_tool, tool_names, TOOL_MAP
        if req.tool not in TOOL_MAP:
            raise HTTPException(status_code=400, detail=f"Unknown tool: {req.tool}")
        logger.info("Direct tool call: %s %s", req.tool, req.args)
        result = await run_tool(req.tool, req.args, ws_send=ws_send)
        return {"ok": True, "tool": req.tool, "result": result}

    # ========== WebSocket ==========

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        ws_clients.add(ws)
        state_ref["ws_connected"] = True
        logger.info("WS client connected (%d total)", len(ws_clients))
        try:
            await ws.send_text(json.dumps({"type": "hello", "persona": persona_mgr.current.id}))
            async for raw in ws.iter_text():
                try:
                    msg = json.loads(raw)
                    state_ref.setdefault("ws_messages", []).append(msg)
                    if state_ref.get("ws_queue"):
                        state_ref["ws_queue"].put_nowait(msg)
                except json.JSONDecodeError as e:
                    logger.warning("WS invalid JSON: %s", e)
        except WebSocketDisconnect:
            logger.info("WS client disconnected")
        finally:
            ws_clients.discard(ws)
            state_ref["ws_connected"] = len(ws_clients) > 0

    return app


# ---------- helpers ----------

_MISSING = object()


def _dig_get(d: dict, path: list[str]):
    cur = d
    for key in path:
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        else:
            return _MISSING
    return cur


def _dig_set(d: dict, path: list[str], value) -> None:
    cur = d
    for key in path[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[key] = nxt
        cur = nxt
    cur[path[-1]] = value


def _deep_merge(dst: dict, src: dict) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v


# ---------- runner ----------

async def serve(
    config_ref: dict,
    persona_mgr: PersonaManager,
    memory: MemoryStore,
    state_ref: dict,
    provider: "LLMProvider",
    port: int = 8765,
    console_dir: Optional[Path] = None,
) -> tuple:
    """启动 ASGI server,返回 (app, server) 元组。"""
    app = make_app(config_ref, persona_mgr, memory, state_ref, provider,
                   console_dir=console_dir)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    logger.info("HTTP+WS ASGI listening on http://127.0.0.1:%d", port)
    asyncio.create_task(server.serve())
    return app, server
