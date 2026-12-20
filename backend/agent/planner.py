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
2. 任务包含多个部分时(例如“先写后端、再写前端、最后验收”,或创建整个项目),**必须拆成有序的多步计划**;只有简单任务才用一个工具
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
13. 做网站/服务器/项目时按顺序拆分(如:写后端 → 写前端页面 → 启动并验证)。**不要**给长期运行的服务器代码设置 write_code 的 run:true(会阻塞到超时);应写完文件后用 run_command 启动并验证,或提示用户手动运行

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

    # 关键:历史对话只作为“上下文文字”放进 user 消息里。
    # 绝不能把工具记录/助手回复作为 assistant 消息塞给 planner,
    # 否则模型会模仿历史里的 "[工具 xxx 执行结果] ..." / 普通聊天格式,而不输出 JSON 计划。
    history_text = _format_history(history)
    user_block = f"【当前用户请求】{user_text}\n【上下文补充】{json.dumps(ctx, ensure_ascii=False)}"
    if history_text:
        user_block = (
            "【最近对话(仅供理解上下文,不是输出格式示例)】\n"
            f"{history_text}\n\n{user_block}"
        )
    user_block += (
        "\n\n请严格只输出 JSON 数组:第一个字符是 [ ,最后一个字符是 ] 。"
        "不要输出解释、Markdown、普通聊天或 [工具 ... 执行结果] 之类的文字。"
    )
    messages.append({"role": "user", "content": user_block})

    timeout = config.get("llm_planner_timeout_s", 30.0)
    max_tokens = int(config.get("llm_planner_max_tokens", 4000))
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
    if result is None:
        logger.warning("Plan parse failed, retrying once; raw=%s", text[:160])
        retry_messages = messages + [
            {"role": "assistant", "content": text[:600]},
            {
                "role": "user",
                "content": (
                    "上面的输出不是合法的 JSON 计划。请重新输出,严格只包含一个 JSON 数组,"
                    '格式: [{"tool":"工具名","args":{...}}] 。不要输出任何其他文字。'
                ),
            },
        ]
        try:
            text2 = await provider.chat(
                retry_messages,
                temperature=0.0,
                max_tokens=max_tokens,
                timeout=timeout,
            )
            result = _parse_plan(text2, valid_tools)
            if result is None:
                logger.warning("Plan parse still failed after retry; raw=%s", text2[:160])
        except Exception as e:
            logger.warning("Plan LLM retry failed: %s", e)
    return result


def _format_history(history: list[dict] | None, max_lines: int = 12) -> str:
    """把最近对话压成纯文字上下文,只保留自然的 user/assistant 内容。

    跳过执行占位、工具记录、以及历史里模型伪造的 "[工具 ...]" 日志,
    避免污染 planner 的输出格式。
    """
    if not history:
        return ""
    lines: list[str] = []
    for m in history[-20:]:
        role = m.get("role")
        content = (m.get("content", "") or "").strip()
        if not content:
            continue
        if role == "user":
            if content.startswith("[select]"):
                continue
            lines.append(f"用户: {content[:400]}")
        elif role == "assistant":
            if (
                content.startswith("(执行: ")
                or content.startswith("[plan]")
                or content.startswith("[工具 ")
            ):
                continue
            lines.append(f"助手: {content[:300]}")
        # role == "tool": planner 不需要原始工具结果,直接忽略
    return "\n".join(lines[-max_lines:])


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
    if not arr:
        # 合法的空数组:说明这次不需要调用工具(普通问答)
        return []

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
    # 非空数组却没有任何合法工具 → 视为解析失败,触发重试
    return cleaned or None
