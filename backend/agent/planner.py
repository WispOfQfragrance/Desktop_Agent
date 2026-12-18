"""Planner — 根据用户意图输出执行计划(JSON 数组)。

用 Persona.plan_style 覆盖默认 SYSTEM_PROMPT,Provider.chat() 发请求。
"""

from __future__ import annotations
import asyncio
import json
import re
from typing import Optional
from utils.logger import get_logger
from persona.schema import Persona
from providers.base import LLMProvider
from agent.tools import TOOL_MAP, TOOL_DESCRIPTIONS

logger = get_logger("planner")


def _build_plan_prompt(names: list[str]) -> str:
    tools = []
    for n in names:
        tools.append(f"  - {n}: {TOOL_DESCRIPTIONS.get(n, '')}")
    tools_text = "\n".join(tools)

    return f"""你是一个任务规划器。根据用户请求和当前上下文,输出一个 JSON 数组作为执行计划。

规划原则:
1. 先理解用户**真正想干什么**,再选工具
2. 优先用一个工具能完成的,尽量不要拆太碎
3. 先搜/读/看,再决定下一步(action before execution)
4. 最多 8 步,每步一个工具调用
5. 写文档/PPT/代码时,**把完整内容放进 args**,不要只写占位符或“内容略”
6. 生成文件默认存到桌面(C:/Users/Administrator/Desktop),用户指定路径时按用户路径
7. 写文档用 write_document(.docx/.md/.txt),做PPT用 create_pptx,写代码用 write_code
8. 用户要“看看周围/用摄像头/拍照”用 camera_capture;分析已有图片用 describe_image
9. 调音量/媒体用 media_control,剪贴板用 clipboard_get/clipboard_set,看窗口用 list_windows
10. 访问网站/看网页内容用 browser_open 打开(真实可见浏览器,自动保留登录态),再用 browser_read 读取;需要点击/输入/滚动用 browser_click / browser_type / browser_scroll
11. 用户已登录过的网站(如 B站)直接 browser_open 对应页面即可;未登录时说明需要用户在弹出的浏览器窗口手动登录
12. 用户要换 Live2D 皮肤/装扮/形象时用 switch_live2d:指定名字就传 {{"name":"..."}};只说"换一个/换个皮肤"就传 {{}};只想看有哪些皮肤就传 {{"list":true}}

规划示例:
用户:帮我看看桌面有什么图片 → [{{"tool":"search_files","args":{{"pattern":"*.png","path":"C:/Users/Administrator/Desktop"}}}}]
用户:把 desktop_agent 拷到 D 盘 → [{{"tool":"run_command","args":{{"command":"xcopy /E /I D:\\\\demo\\\\Agent\\\\Desktop_Agent D:\\\\Desktop_Agent_copy"}}}}]
用户:帮我写一份关于AI的Word文档放桌面 → [{{"tool":"write_document","args":{{"path":"C:/Users/Administrator/Desktop/AI介绍.docx","title":"AI 介绍","content":"# 什么是 AI\\n- ..."}}}}]
用户:做一个介绍我项目的PPT放桌面 → [{{"tool":"create_pptx","args":{{"path":"C:/Users/Administrator/Desktop/项目介绍.pptx","title":"项目介绍","slides":[{{"title":"项目背景","bullets":["..."]}}]}}}}]
用户:看看我周围有什么 → [{{"tool":"camera_capture","args":{{"analyze":true}}}}]
用户:拍张照片看看有几个人,把结果文字录到桌面,照片也放桌面 → [{{"tool":"camera_capture","args":{{"path":"C:/Users/Administrator/Desktop/camera_photo.jpg","analyze":true,"result_path":"C:/Users/Administrator/Desktop/camera_result.txt","prompt":"请数清楚这张照片里有几个人,并描述画面中的物体"}}}}]
用户:访问B站用我的账户登录看看有什么消息 → [{{"tool":"browser_open","args":{{"url":"https://message.bilibili.com/"}}}},{{"tool":"browser_read","args":{{"limit":3000}}}}]
用户:打开我的B站主页 → [{{"tool":"browser_open","args":{{"url":"https://www.bilibili.com/"}}}}]
用户:拍张照片看看有几个人,把结果文字录到桌面,照片也放桌面 → [{{"tool":"camera_capture","args":{{"path":"C:/Users/Administrator/Desktop/camera_photo.jpg","analyze":true,"result_path":"C:/Users/Administrator/Desktop/camera_result.txt","prompt":"请数清楚这张照片里有几个人,并描述画面中的物体"}}}}]
用户:换个大肥鱼的皮肤 → [{{"tool":"switch_live2d","args":{{"name":"大肥鱼"}}}}]
用户:帮我换个皮肤/换个装扮 → [{{"tool":"switch_live2d","args":{{}}}}]
用户:现在有哪些Live2D皮肤 → [{{"tool":"switch_live2d","args":{{"list":true}}}}]

格式:**只输出 JSON 数组**,不要 markdown,不要前后缀文字:
[{{"tool": "工具名", "args": {{...}}}}, ...]

可用工具:
{tools_text}
"""


async def make_plan(
    user_text: str,
    ctx: dict,
    *,
    provider: LLMProvider,
    persona: Persona,
    config: dict,
    history: list[dict] | None = None,
) -> Optional[list[dict]]:
    """让 LLM 先输出一个 JSON plan(list[dict])。不会抛异常,失败返回 None。"""
    if not config.get("llm_enabled", True):
        return None

    all_tools = list(TOOL_MAP.keys())
    valid_tools = set(all_tools) | set(persona.tools_extra)

    messages = [
        *persona.messages(),
        {"role": "system", "content": _build_plan_prompt(all_tools)},
    ]

    # 关键:把历史对话喂给 planner!
    # 只取 user/assistant,跳过 tool 消息(planner 不需要)
    if history:
        for m in history[-20:]:  # 最多最近 20 条(留 token 给 plan)
            role = m.get("role")
            content = m.get("content", "") or ""
            if role in ("user", "assistant"):
                if role == "assistant" and content.startswith("(执行: "):
                    continue
                messages.append({"role": role, "content": content[:1500]})
            elif role == "tool":
                try:
                    obj = json.loads(content)
                    tool = obj.get("tool", "")
                    res = json.dumps(obj.get("result"), ensure_ascii=False)
                except Exception:
                    tool, res = "", content
                messages.append({
                    "role": "assistant",
                    "content": f"[工具 {tool} 执行结果] {res[:400]}",
                })

    messages.append({
        "role": "user",
        "content": f"【当前用户请求】{user_text}\n【上下文补充】{json.dumps(ctx, ensure_ascii=False)}",
    })

    timeout = config.get("llm_planner_timeout_s", 20.0)
    max_tokens = int(config.get("llm_planner_max_tokens", 2500))
    try:
        text = await provider.chat(
            messages,
            temperature=0.2,
            max_tokens=max_tokens,
            timeout=timeout,
        )
    except Exception as e:
        logger.warning("Plan LLM failed: %s", e)
        return None

    result = _parse_plan(text, valid_tools)
    if not result:
        logger.info("Plan parse failed, raw=%s", text[:100])
    return result


def _parse_plan(text: str, valid_tools: set[str]) -> Optional[list[dict]]:
    # 直接 JSON
    try:
        arr = json.loads(text.strip())
    except json.JSONDecodeError:
        # markdown 代码块
        m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.DOTALL)
        if m:
            try:
                arr = json.loads(m.group(1))
            except Exception:
                arr = None
        else:
            # 找第一对 [ ... ]
            m = re.search(r"\[.*\]", text, re.DOTALL)
            if m:
                try:
                    arr = json.loads(m.group(0))
                except Exception:
                    arr = None
            else:
                arr = None

    if not isinstance(arr, list):
        return None

    cleaned = []
    for item in arr[:10]:  # 最多 10 步
        if not isinstance(item, dict):
            continue
        tool = item.get("tool", "")
        args = item.get("args", {})
        if tool not in valid_tools:
            continue
        if not isinstance(args, dict):
            args = {}
        cleaned.append({"tool": tool, "args": args})
    return cleaned or None
