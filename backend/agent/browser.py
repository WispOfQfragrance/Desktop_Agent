"""真实浏览器控制 — 基于 Playwright 驱动本机 Edge/Chrome(可见窗口 + 持久化登录态)。

登录态保存在 backend/data/browser_profile,用户只需在首次打开的浏览器窗口里手动登录一次
(例如扫码登录 B站),之后 Agent 可直接复用该 profile 访问需要登录的页面。

所有 Playwright 同步对象都必须在同一线程里调用,因此这里用单线程 executor 串行执行。
"""
from __future__ import annotations
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from utils.logger import get_logger

logger = get_logger("browser")

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_DATA_DIR = _BACKEND_DIR / "data"
_PROFILE_DIR = _DATA_DIR / "browser_profile"
_TMP_DIR = _DATA_DIR / "tmp"
_DEFAULT_TEXT_LIMIT = 4000

# Playwright 启动时需要可用临时目录;部分 Windows 环境的 8.3 短路径权限异常,统一指向项目内目录
_TMP_DIR.mkdir(parents=True, exist_ok=True)
_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
os.environ["TEMP"] = str(_TMP_DIR)
os.environ["TMP"] = str(_TMP_DIR)

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser")
_pw = None
_ctx = None


def _launch():
    """启动(或复用)持久化浏览器上下文。只允许在 _executor 线程内调用。"""
    global _pw, _ctx
    if _ctx is not None:
        try:
            if _ctx.pages:
                return _ctx
        except Exception:
            pass
        try:
            _ctx.close()
        except Exception:
            pass
        _ctx = None

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise RuntimeError(
            "playwright 未安装,请执行: pip install playwright (无需 playwright install,直接复用本机 Edge)"
        ) from e

    if _pw is None:
        _pw = sync_playwright().start()

    last_err = None
    for channel in ("msedge", "chrome", None):
        try:
            kwargs = dict(
                user_data_dir=str(_PROFILE_DIR),
                headless=False,
                args=["--start-maximized", "--disable-blink-features=AutomationControlled"],
                viewport=None,
                locale="zh-CN",
                accept_downloads=True,
            )
            if channel:
                kwargs["channel"] = channel
            _ctx = _pw.chromium.launch_persistent_context(**kwargs)
            logger.info("Browser launched (channel=%s)", channel or "bundled")
            return _ctx
        except Exception as e:
            last_err = e
            logger.warning("Browser launch failed (channel=%s): %s", channel, e)
    raise RuntimeError(f"无法启动浏览器(请确认已安装 Edge 或 Chrome): {last_err}")


def _active_page():
    ctx = _launch()
    pages = [p for p in ctx.pages if not p.is_closed()]
    if not pages:
        return ctx.new_page()
    # 取最近打开的/最后一个活动页面
    page = pages[-1]
    try:
        page.bring_to_front()
    except Exception:
        pass
    return page


def _page_text(page, limit: int = _DEFAULT_TEXT_LIMIT) -> str:
    try:
        txt = page.inner_text("body", timeout=5000)
    except Exception:
        try:
            txt = page.content()
        except Exception:
            txt = ""
    txt = "\n".join(line.rstrip() for line in txt.splitlines() if line.strip())
    if limit and len(txt) > limit:
        txt = txt[:limit] + f"\n...(已截断,共 {len(txt)} 字)"
    return txt


def _run(fn):
    return _executor.submit(fn).result(timeout=90)


# ============== 对外操作(同步,内部自动切到浏览器线程) ==============

def browser_open(url: str = "", wait_ms: int = 2500, limit: int = _DEFAULT_TEXT_LIMIT) -> dict:
    url = (url or "").strip()
    if url and not url.startswith(("http://", "https://")):
        url = "https://" + url

    def _do():
        page = _active_page()
        if url:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(max(0, int(wait_ms)))
        return {
            "ok": True,
            "url": page.url,
            "title": page.title(),
            "text": _page_text(page, int(limit)),
            "note": "这是真实的可见浏览器窗口,登录态会持久保存;需要用户手动登录时可直接在该窗口操作。",
        }

    try:
        return _run(_do)
    except Exception as e:
        logger.error("browser_open failed: %s", e)
        return {"ok": False, "error": str(e)}


def browser_read(limit: int = _DEFAULT_TEXT_LIMIT) -> dict:
    def _do():
        page = _active_page()
        return {
            "ok": True,
            "url": page.url,
            "title": page.title(),
            "text": _page_text(page, int(limit)),
        }

    try:
        return _run(_do)
    except Exception as e:
        logger.error("browser_read failed: %s", e)
        return {"ok": False, "error": str(e)}


def _find_locator(page, target: str):
    """按 CSS 选择器 / 文本 / 占位符定位元素。"""
    target = target.strip()
    loc = page.locator(target)
    try:
        if loc.count() > 0:
            return loc
    except Exception:
        pass
    for getter in (page.get_by_placeholder, page.get_by_role):
        try:
            if getter is page.get_by_placeholder:
                loc = page.get_by_placeholder(target)
            else:
                loc = page.get_by_role("button", name=target)
            if loc.count() > 0:
                return loc
        except Exception:
            continue
    return page.get_by_text(target, exact=False)


def browser_click(target: str, nth: int = 0, wait_ms: int = 1200) -> dict:
    def _do():
        page = _active_page()
        loc = _find_locator(page, target)
        count = loc.count()
        if count <= 0:
            return {"ok": False, "error": f"没找到可点击元素: {target}", "url": page.url}
        idx = min(max(0, int(nth)), count - 1)
        loc.nth(idx).click(timeout=8000)
        page.wait_for_timeout(int(wait_ms))
        return {
            "ok": True,
            "url": page.url,
            "title": page.title(),
            "text": _page_text(page, 1500),
        }

    try:
        return _run(_do)
    except Exception as e:
        logger.error("browser_click failed: %s", e)
        return {"ok": False, "error": str(e)}


def browser_type(target: str, text: str, enter: bool = False, wait_ms: int = 800) -> dict:
    def _do():
        page = _active_page()
        if target.strip():
            loc = _find_locator(page, target)
            if loc.count() <= 0:
                return {"ok": False, "error": f"没找到输入框: {target}", "url": page.url}
            loc.first.fill(str(text), timeout=8000)
        else:
            page.keyboard.type(str(text))
        if enter:
            page.keyboard.press("Enter")
        page.wait_for_timeout(int(wait_ms))
        return {"ok": True, "url": page.url, "title": page.title()}

    try:
        return _run(_do)
    except Exception as e:
        logger.error("browser_type failed: %s", e)
        return {"ok": False, "error": str(e)}


def browser_press(key: str, wait_ms: int = 800) -> dict:
    def _do():
        page = _active_page()
        page.keyboard.press(key)
        page.wait_for_timeout(int(wait_ms))
        return {"ok": True, "url": page.url, "title": page.title()}

    try:
        return _run(_do)
    except Exception as e:
        logger.error("browser_press failed: %s", e)
        return {"ok": False, "error": str(e)}


def browser_scroll(direction: str = "down", times: int = 3, wait_ms: int = 600) -> dict:
    def _do():
        page = _active_page()
        delta = 700 if str(direction).lower() != "up" else -700
        for _ in range(max(1, min(int(times), 20))):
            page.mouse.wheel(0, delta)
            page.wait_for_timeout(int(wait_ms))
        return {"ok": True, "url": page.url, "title": page.title(), "text": _page_text(page, 2000)}

    try:
        return _run(_do)
    except Exception as e:
        logger.error("browser_scroll failed: %s", e)
        return {"ok": False, "error": str(e)}


def browser_screenshot(path: str = "") -> dict:
    def _do():
        page = _active_page()
        if not path:
            desktop = Path(os.path.expanduser("~")) / "Desktop"
            desktop.mkdir(parents=True, exist_ok=True)
            out = desktop / f"browser_{int(time.time())}.png"
        else:
            out = Path(path)
            out.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out))
        return {"ok": True, "path": str(out.resolve()), "url": page.url, "title": page.title()}

    try:
        return _run(_do)
    except Exception as e:
        logger.error("browser_screenshot failed: %s", e)
        return {"ok": False, "error": str(e)}


def browser_close() -> dict:
    global _ctx
    def _do():
        global _ctx
        if _ctx is not None:
            try:
                _ctx.close()
            except Exception:
                pass
            _ctx = None
        return {"ok": True}

    try:
        return _run(_do)
    except Exception as e:
        return {"ok": False, "error": str(e)}
