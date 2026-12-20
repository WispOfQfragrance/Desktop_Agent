"""执行工具 — 截图、文件操作、键鼠控制。

所有 async,返回 bool 表示成功与否。
"""

from __future__ import annotations
import asyncio
import os
import shutil
import subprocess
from pathlib import Path
import pyautogui
from utils.logger import get_logger

logger = get_logger("tools")


# ============== 键鼠 ==============

async def tool_move_cursor(args: dict) -> bool:
    pyautogui.moveTo(int(args.get("x", 0)), int(args.get("y", 0)), duration=0.2)
    return True


async def tool_click_at(args: dict) -> bool:
    pyautogui.click(int(args.get("x", 0)), int(args.get("y", 0)))
    return True


async def tool_type_text(args: dict) -> bool:
    # pyautogui.typewrite 只支持 ASCII,中文用剪贴板
    text = str(args.get("text", ""))
    if any(ord(c) > 127 for c in text):
        try:
            import pyperclip
            import keyboard  # 可选
            pyperclip.copy(text)
            pyautogui.hotkey("ctrl", "v")
        except ImportError:
            pyautogui.typewrite(text, interval=0.02)
    else:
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
        subprocess.Popen([name], shell=True, env=_venv_env())
        return True
    except Exception as e:
        logger.error("open_app failed: %s", e)
        return False


async def tool_wait(args: dict) -> bool:
    await asyncio.sleep(int(args.get("ms", 0)) / 1000.0)
    return True


# ============== 截图 ==============

async def tool_take_screenshot(args: dict) -> bool | dict:
    """保存全屏截图到文件。
    args:
      path: str  保存路径,默认桌面/screenshot_时间戳.png
      left/top/width/height: 可选区域截图
    永远返回 {"ok": bool, "path": str?, "error": str?}
    """
    import time
    path = args.get("path")
    if not path:
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        os.makedirs(desktop, exist_ok=True)
        path = os.path.join(desktop, f"screenshot_{int(time.time())}.png")

    left = args.get("left")
    top = args.get("top")
    w = args.get("width")
    h = args.get("height")
    region = None
    if left is not None and top is not None and w is not None and h is not None:
        region = (int(left), int(top), int(w), int(h))

    def _do() -> str:
        # 优先 Pillow 原生截图(稳定,不依赖 pyscreeze)
        try:
            from PIL import ImageGrab
            if region:
                img = ImageGrab.grab(bbox=region)
            else:
                img = ImageGrab.grab()
        except ImportError:
            # 回退 pyautogui
            img = pyautogui.screenshot(region=region)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        img.save(path)
        return os.path.abspath(path)

    try:
        full_path = await asyncio.to_thread(_do)
        logger.info("Screenshot saved: %s", full_path)
        return {"ok": True, "path": full_path}
    except Exception as e:
        logger.error("Screenshot failed: %s", e)
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# ============== 文件 ==============

async def tool_write_file(args: dict) -> bool:
    """写文件(覆盖)。
    args: {path: str, content: str}
    """
    path = args.get("path")
    content = str(args.get("content", ""))
    if not path:
        return False
    old_text = None
    try:
        from agent import reviews as _reviews
        old_text = _reviews.read_text_for_diff(path)
    except Exception:
        old_text = None
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    try:
        if old_text is not None:
            from agent import reviews as _reviews
            _reviews.record_change(path, old_text, content)
    except Exception as e:
        logger.warning("Record review failed: %s", e)
    logger.info("Write file: %s (%d bytes)", path, len(content))
    return True


async def tool_append_file(args: dict) -> bool:
    """追加到文件末尾。"""
    path = args.get("path")
    content = str(args.get("content", ""))
    if not path:
        return False
    old_text = None
    try:
        from agent import reviews as _reviews
        old_text = _reviews.read_text_for_diff(path)
    except Exception:
        old_text = None
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(content)
    try:
        if old_text is not None:
            from agent import reviews as _reviews
            _reviews.record_change(path, old_text, old_text + content)
    except Exception as e:
        logger.warning("Record review failed: %s", e)
    logger.info("Append file: %s", path)
    return True


async def tool_read_file(args: dict) -> dict:
    """读文件内容,返回 dict{ok, content/truncated, path}。
    /api/chat 里用 tool_read_file 拿到内容后,再告诉 LLM 下一步做什么。
    """
    path = args.get("path")
    if not path or not os.path.exists(path):
        return {"ok": False, "error": f"File not found: {path}"}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        # 防爆 prompt,截前 3000 字
        truncated = False
        if len(content) > 3000:
            content = content[:3000] + "\n...(truncated)"
            truncated = True
        return {"ok": True, "content": content, "truncated": truncated, "path": path}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_list_files(args: dict) -> dict:
    """列目录。"""
    path = args.get("path") or "."
    if not os.path.isdir(path):
        return {"ok": False, "error": f"Not a directory: {path}"}
    try:
        entries = []
        for name in sorted(os.listdir(path))[:200]:
            full = os.path.join(path, name)
            is_dir = os.path.isdir(full)
            size = os.path.getsize(full) if os.path.isfile(full) else 0
            entries.append({"name": name, "is_dir": is_dir, "size": size})
        return {"ok": True, "entries": entries, "path": path}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_delete_file(args: dict) -> bool:
    path = args.get("path")
    if not path or not os.path.exists(path):
        return False
    if os.path.isfile(path):
        os.remove(path)
    elif os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    logger.info("Deleted: %s", path)
    return True


def _venv_env() -> dict:
    """构造优先使用项目 .venv Python 的子进程环境变量。"""
    import sys
    env = os.environ.copy()
    exe_dir = Path(sys.executable).resolve().parent
    env["VIRTUAL_ENV"] = str(exe_dir.parent)
    env["PATH"] = str(exe_dir) + os.pathsep + env.get("PATH", "")
    env.pop("PYTHONPATH", None)
    return env


async def tool_run_command(args: dict) -> dict:
    """运行 shell 命令。
    args: {command: str, timeout: int(默认10)}
    返回 {ok, stdout, stderr, returncode}
    """
    cmd = str(args.get("command", ""))
    timeout = int(args.get("timeout", 10))
    if not cmd:
        return {"ok": False, "error": "Empty command"}
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_venv_env(),
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return {"ok": False, "error": f"Timeout after {timeout}s"}
        return {
            "ok": proc.returncode == 0,
            "stdout": stdout.decode("utf-8", errors="replace")[:2000],
            "stderr": stderr.decode("utf-8", errors="replace")[:1000],
            "returncode": proc.returncode,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_search_files(args: dict) -> dict:
    """按名称/扩展名搜文件(Windows PowerShell Get-ChildItem)。
    args:
      path: str    起始目录(默认 C:\\Users)
      pattern: str 文件名模式,如 *.png, photo*, *.txt(默认 *)
      limit: int   最多返回几条(默认 30)
    返回 {ok, matches: [{path, size}], count}
    """
    import fnmatch as _fm
    root = str(args.get("path") or os.path.expanduser("~"))
    pattern = str(args.get("pattern") or "*")
    limit = int(args.get("limit", 30))

    matches = []
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            # 跳过系统目录加速
            dirnames[:] = [d for d in dirnames if d not in {
                "AppData", "$Recycle.Bin", "System Volume Information",
                "node_modules", ".git", "__pycache__", ".venv", "venv",
            }]
            for fn in filenames:
                if _fm.fnmatch(fn, pattern):
                    full = os.path.join(dirpath, fn)
                    try:
                        sz = os.path.getsize(full)
                    except OSError:
                        continue
                    matches.append({"path": full, "size": sz})
                    if len(matches) >= limit:
                        break
            if len(matches) >= limit:
                break
    except PermissionError:
        pass
    except Exception as e:
        return {"ok": False, "error": str(e)}

    return {"ok": True, "matches": matches, "count": len(matches)}


# ============== 办公文档 ==============

async def tool_write_document(args: dict) -> dict:
    """写文档:.docx / .md / .txt"""
    from agent.office import write_document
    path = str(args.get("path") or "").strip()
    fmt = str(args.get("format") or "").lower().lstrip(".")
    if not path:
        return {"ok": False, "error": "缺少 path"}
    if fmt and not os.path.splitext(path)[1]:
        path = f"{path}.{fmt}"
    content = args.get("content", "")
    if isinstance(content, list):
        content = "\n".join(str(x) for x in content)
    content = str(content)
    title = str(args.get("title") or "")
    old_text = None
    try:
        from agent import reviews as _reviews
        old_text = _reviews.read_text_for_diff(path)
    except Exception:
        old_text = None
    try:
        real = await asyncio.to_thread(write_document, path, content, title)
        try:
            if old_text is not None:
                from agent import reviews as _reviews
                new_text = _reviews.read_text_for_diff(real)
                if new_text is not None:
                    _reviews.record_change(real, old_text, new_text)
        except Exception as e:
            logger.warning("Record review failed: %s", e)
        logger.info("Document written: %s", real)
        return {"ok": True, "path": real}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_create_pptx(args: dict) -> dict:
    """生成 PPT(.pptx)。args: {path, title?, subtitle?, slides: [{title, bullets:[str]}]}"""
    from agent.office import create_pptx
    path = str(args.get("path") or "").strip()
    if not path:
        return {"ok": False, "error": "缺少 path"}
    if not os.path.splitext(path)[1]:
        path = path + ".pptx"
    slides = args.get("slides") or args.get("pages") or []
    try:
        info = await asyncio.to_thread(
            create_pptx, path, str(args.get("title") or ""), slides, str(args.get("subtitle") or "")
        )
        logger.info("PPTX written: %s (%d slides)", info["path"], info["slides"])
        return {"ok": True, **info}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_write_code(args: dict) -> dict:
    """写代码文件,Python 会做语法检查,run=True 时执行。"""
    from agent.office import write_code_document
    path = str(args.get("path") or "").strip()
    if not path:
        return {"ok": False, "error": "缺少 path"}
    code = args.get("code", args.get("content", ""))
    if isinstance(code, list):
        code = "\n".join(str(x) for x in code)
    code = str(code)
    run = bool(args.get("run", False))
    old_text = None
    try:
        from agent import reviews as _reviews
        old_text = _reviews.read_text_for_diff(path)
    except Exception:
        old_text = None
    try:
        info = await asyncio.to_thread(write_code_document, path, code, run)
        try:
            if old_text is not None:
                from agent import reviews as _reviews
                new_text = _reviews.read_text_for_diff(info["path"])
                if new_text is not None:
                    _reviews.record_change(info["path"], old_text, new_text)
        except Exception as e:
            logger.warning("Record review failed: %s", e)
        logger.info("Code written: %s (syntax_ok=%s)", info["path"], info["syntax_ok"])
        return {"ok": True, **info}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ============== 电脑外设 ==============

async def tool_clipboard_get(args: dict) -> dict:
    from agent.peripherals import clipboard_get
    try:
        text = await asyncio.to_thread(clipboard_get)
        return {"ok": True, "text": text[:5000], "length": len(text)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_clipboard_set(args: dict) -> dict:
    from agent.peripherals import clipboard_set
    text = str(args.get("text", ""))
    try:
        await asyncio.to_thread(clipboard_set, text)
        return {"ok": True, "length": len(text)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_media_control(args: dict) -> dict:
    """媒体/音量键控制: play_pause/next/prev/stop/volume_up/volume_down/mute"""
    from agent.peripherals import media_control
    try:
        return await asyncio.to_thread(
            media_control, str(args.get("action") or ""), int(args.get("times", 1))
        )
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_list_windows(args: dict) -> dict:
    from agent.peripherals import list_visible_windows
    limit = int(args.get("limit", 50))
    try:
        wins = await asyncio.to_thread(list_visible_windows, limit)
        return {"ok": True, "count": len(wins), "windows": wins}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_open_url(args: dict) -> dict:
    from agent.peripherals import open_url
    url = str(args.get("url") or "").strip()
    if not url:
        return {"ok": False, "error": "缺少 url"}
    try:
        real = await asyncio.to_thread(open_url, url)
        return {"ok": True, "url": real}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_lock_screen(args: dict) -> dict:
    from agent.peripherals import lock_screen
    try:
        await asyncio.to_thread(lock_screen)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ============== 摄像头 / 视觉 ==============

async def tool_camera_capture(args: dict) -> dict:
    """打开摄像头拍一张照片保存,可选调用视觉模型描述环境。"""
    import time as _time
    from agent.camera import capture_frame
    idx = int(args.get("camera_index", args.get("index", 0)))
    path = args.get("path")
    if not path:
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        os.makedirs(desktop, exist_ok=True)
        path = os.path.join(desktop, f"camera_{int(_time.time())}.jpg")
    try:
        info = await asyncio.to_thread(capture_frame, str(path), idx)
    except Exception as e:
        logger.error("camera capture failed: %s", e)
        return {"ok": False, "error": str(e)}

    result = {"ok": True, **info}
    if args.get("analyze", True):
        from agent import vision
        vis = await asyncio.to_thread(
            vision.describe_image, info["path"], str(args.get("prompt") or "")
        )
        if vis.get("ok"):
            result["description"] = vis.get("description", "")
            result["vision_model"] = vis.get("model", "")
            result_path = args.get("result_path")
            if result_path:
                try:
                    rp = Path(str(result_path))
                    rp.parent.mkdir(parents=True, exist_ok=True)
                    rp.write_text(
                        f"照片: {info['path']}\n\n识别结果:\n{result['description']}\n",
                        encoding="utf-8",
                    )
                    result["result_path"] = str(rp.resolve())
                except Exception as e:
                    result["result_write_error"] = str(e)
        else:
            result["vision_note"] = vis.get("error", "视觉分析不可用")
    return result


async def tool_describe_image(args: dict) -> dict:
    """用视觉模型描述已有图片内容。"""
    path = str(args.get("path") or "")
    if not path or not os.path.exists(path):
        return {"ok": False, "error": f"图片不存在: {path}"}
    from agent import vision
    try:
        return await asyncio.to_thread(
            vision.describe_image, path, str(args.get("prompt") or "")
        )
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ============== 浏览器 ==============

async def tool_browser_open(args: dict) -> dict:
    from agent import browser
    try:
        return await asyncio.to_thread(
            browser.browser_open,
            str(args.get("url") or ""),
            int(args.get("wait_ms", 2500)),
            int(args.get("limit", 4000)),
        )
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_browser_read(args: dict) -> dict:
    from agent import browser
    try:
        return await asyncio.to_thread(browser.browser_read, int(args.get("limit", 4000)))
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_browser_click(args: dict) -> dict:
    from agent import browser
    try:
        return await asyncio.to_thread(
            browser.browser_click,
            str(args.get("target") or ""),
            int(args.get("nth", 0)),
        )
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_browser_type(args: dict) -> dict:
    from agent import browser
    try:
        return await asyncio.to_thread(
            browser.browser_type,
            str(args.get("target") or ""),
            str(args.get("text") or ""),
            bool(args.get("enter", False)),
        )
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_browser_press(args: dict) -> dict:
    from agent import browser
    try:
        return await asyncio.to_thread(browser.browser_press, str(args.get("key") or "Enter"))
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_browser_scroll(args: dict) -> dict:
    from agent import browser
    try:
        return await asyncio.to_thread(
            browser.browser_scroll,
            str(args.get("direction") or "down"),
            int(args.get("times", 3)),
        )
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_browser_screenshot(args: dict) -> dict:
    from agent import browser
    try:
        return await asyncio.to_thread(browser.browser_screenshot, str(args.get("path") or ""))
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def tool_switch_live2d(args: dict) -> dict:
    """切换桌面 Live2D 角色皮肤 / 查看可用皮肤。"""
    from agent import live2d as live2d_mod
    action = str(args.get("action", "") or "").strip().lower()
    if args.get("list") or action in ("list", "show", "查看", "列表"):
        models = live2d_mod.discover_models()
        cur = live2d_mod.current_model(models)
        return {
            "ok": True,
            "current": cur["name"] if cur else None,
            "available": [
                {"name": m["name"], "folder": m["folder"], "model_file": m["model_file"]}
                for m in models
            ],
        }
    query = args.get("name") or args.get("skin") or args.get("model") or ""
    return live2d_mod.switch_model(str(query))


async def tool_browser_close(args: dict) -> dict:
    from agent import browser
    try:
        return await asyncio.to_thread(browser.browser_close)
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ============== 注册表 ==============

# 工具描述(planner / webapi 共享)
TOOL_DESCRIPTIONS = {
    "take_screenshot": "全屏截图保存到文件。args: {path?: str} (不填 path 默认存桌面 screenshot_时间戳.png)",
    "write_document": "写文档(Word/文本)。args: {path: str(支持 .docx/.md/.txt), title?: str, content: str(支持 #/## 标题、- 列表)}。【用户要写文档/报告/方案/Word 时用这个】",
    "create_pptx": "做 PPT(.pptx)。args: {path: str, title?: str(封面标题), subtitle?: str, slides: [{title: str, bullets: [str], notes?: str}]}。【用户要做 PPT/幻灯片/演示文稿时用这个,slides 里写完整内容】",
    "write_code": "写代码文件并检查语法(.py 会 ast 校验;run=true 会运行 Python 并返回输出)。args: {path: str, code: str, run?: bool}。【用户要求写代码/脚本时用这个】",
    "write_file": "写文件(覆盖)。args: {path: str, content: str}",
    "append_file": "追加内容到文件末尾。args: {path: str, content: str}",
    "read_file": "读文件内容(前3000字)。args: {path: str} — 返回 {ok, content, path}",
    "list_files": "列目录。args: {path?: str} — 返回 {ok, entries: [{name, is_dir, size}]}",
    "search_files": "按文件名/扩展名搜索文件。args: {path?: str, pattern?: str(通配符如*.png), limit?: int(默认30)} — 返回 {ok, matches: [{path, size}]}。【找图片/文档/音乐等一律用这个工具】",
    "delete_file": "删文件或目录。args: {path: str}",
    "run_command": "执行 shell 命令并返回 stdout/stderr。args: {command: str, timeout?: int}(秒,默认10)",
    "move_cursor": "移动鼠标。args: {x: int, y: int}",
    "click_at": "点击坐标。args: {x: int, y: int}",
    "type_text": "输入文字(中文会用剪贴板)。args: {text: str}",
    "press_keys": "按组合键。args: {keys: [str]} 例如 {keys: ['ctrl','c']}",
    "open_app": "打开程序。args: {name: str} 例如 {name: 'notepad.exe'}",
    "wait": "等待(毫秒)。args: {ms: int}",
    "clipboard_get": "读取剪贴板当前文本。args: {} — 返回 {ok, text, length}",
    "clipboard_set": "把文本写入剪贴板。args: {text: str}",
    "media_control": "控制媒体/音量键。args: {action: 'play_pause'|'next'|'prev'|'stop'|'volume_up'|'volume_down'|'mute', times?: int(默认1)}",
    "list_windows": "列出当前所有可见窗口。args: {limit?: int(默认50)} — 返回 {ok, windows:[{title, category}]}",
    "open_url": "在默认浏览器打开网址。args: {url: str}",
    "lock_screen": "锁定电脑屏幕。args: {}",
    "camera_capture": "打开电脑摄像头拍一张照片保存到桌面(或指定 path),并用多模态模型识别画面中的人/物体/场景。args: {path?: str, camera_index?: int(默认0), analyze?: bool(默认true), prompt?: str, result_path?: str(可选,把识别结果写入该文本文件)}。返回 {ok, path, width, height, description?, result_path?}。【用户说看看周围/拍照/用摄像头看看/图片里有什么时用这个】",
    "describe_image": "用视觉模型分析一张已有图片的内容。args: {path: str, prompt?: str} — 返回 {ok, description} 或 {ok:false, error}",
    "browser_open": "用真实可见的浏览器(Edge/Chrome,持久化登录态)打开或跳转网页,并返回页面标题和正文文字。args: {url?: str, wait_ms?: int(默认2500), limit?: int(默认4000)}。【访问网站/B站/查看消息/需要登录的网页用这个;用户首次未登录时会打开登录页,需用户在弹出的浏览器窗口里手动扫码登录,登录态会被保存】",
    "browser_read": "读取当前浏览器页面的标题、网址和正文文字。args: {limit?: int(默认4000)} — 返回 {ok, url, title, text}",
    "browser_click": "点击当前页面上的元素(可按文字或 CSS 选择器匹配)。args: {target: str, nth?: int(默认0)} — 例如 {target:'登录'} 或 {target:'#login-btn'}",
    "browser_type": "在当前页面输入文字(可按占位符/选择器定位输入框,也可 target 留空输入到当前焦点)。args: {target?: str, text: str, enter?: bool(默认false)}",
    "browser_press": "在当前页面按键盘按键。args: {key: str} 例如 {key:'Enter'} / {key:'PageDown'}",
    "browser_scroll": "滚动当前页面查看更多内容。args: {direction?: 'down'|'up', times?: int(默认3)}",
    "browser_screenshot": "截取当前浏览器页面保存为图片(默认存桌面 browser_时间戳.png)。args: {path?: str}",
    "browser_close": "关闭由 Agent 打开的浏览器窗口。args: {}",
    "switch_live2d": "切换桌面宠物的 Live2D 皮肤(装扮/模型),或查看可用皮肤。args: {name?: str(皮肤名称,如 '大肥鱼' / '胡桃' / '原神';不填则自动切换到下一套皮肤), list?: bool(仅查看当前及可用皮肤列表)}。返回 {ok, name, folder, model_file, available}。【用户说换皮肤/换装/换个形象/切换live2d/换大肥鱼/有哪些皮肤时用这个】",
}

TOOL_MAP = {
    # 键鼠
    "move_cursor": tool_move_cursor,
    "click_at": tool_click_at,
    "type_text": tool_type_text,
    "press_keys": tool_press_keys,
    "open_app": tool_open_app,
    "wait": tool_wait,
    # 截图
    "take_screenshot": tool_take_screenshot,
    # 文件
    "write_file": tool_write_file,
    "append_file": tool_append_file,
    "read_file": tool_read_file,
    "list_files": tool_list_files,
    "search_files": tool_search_files,
    "delete_file": tool_delete_file,
    # 办公文档 / 代码
    "write_document": tool_write_document,
    "create_pptx": tool_create_pptx,
    "write_code": tool_write_code,
    # 电脑外设
    "clipboard_get": tool_clipboard_get,
    "clipboard_set": tool_clipboard_set,
    "media_control": tool_media_control,
    "list_windows": tool_list_windows,
    "open_url": tool_open_url,
    "lock_screen": tool_lock_screen,
    # 摄像头 / 视觉
    "camera_capture": tool_camera_capture,
    "describe_image": tool_describe_image,
    # 浏览器
    "browser_open": tool_browser_open,
    "browser_read": tool_browser_read,
    "browser_click": tool_browser_click,
    "browser_type": tool_browser_type,
    "browser_press": tool_browser_press,
    "browser_scroll": tool_browser_scroll,
    "browser_screenshot": tool_browser_screenshot,
    "browser_close": tool_browser_close,
    # Live2D 皮肤
    "switch_live2d": tool_switch_live2d,
    # 命令
    "run_command": tool_run_command,
}

# 有返回值(不是 bool)的工具 — /api/chat 需要区分
TOOLS_WITH_RESULT = {
    "read_file", "list_files", "run_command", "search_files",
    "write_document", "create_pptx", "write_code",
    "clipboard_get", "clipboard_set", "media_control", "list_windows",
    "open_url", "lock_screen", "camera_capture", "describe_image",
    "browser_open", "browser_read", "browser_click", "browser_type",
    "browser_press", "browser_scroll", "browser_screenshot", "browser_close",
    "switch_live2d",
}


async def run_tool(name: str, args: dict, ws_send=None) -> bool | dict:
    fn = TOOL_MAP.get(name)
    if not fn:
        logger.error("Unknown tool: %s", name)
        err = {"ok": False, "error": f"Unknown tool: {name}"}
        return err if name in TOOLS_WITH_RESULT else False
    try:
        return await fn(args)
    except Exception as e:
        logger.error("Tool %s failed: %s", name, e, exc_info=True)
        err = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return err if name in TOOLS_WITH_RESULT else {"ok": False, "error": str(e)}


def tool_names() -> list[str]:
    return list(TOOL_MAP.keys())
