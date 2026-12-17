"""电脑外设控制 — 剪贴板 / 音量媒体键 / 窗口枚举 / 打开网页 / 锁屏。"""
from __future__ import annotations
import ctypes
import webbrowser
from utils.logger import get_logger

logger = get_logger("peripherals")

MEDIA_KEYS = {
    "play_pause": "playpause",
    "playpause": "playpause",
    "next": "nexttrack",
    "next_track": "nexttrack",
    "prev": "prevtrack",
    "prev_track": "prevtrack",
    "stop": "stop",
    "volume_up": "volumeup",
    "volume_down": "volumedown",
    "mute": "volumemute",
    "toggle_mute": "volumemute",
}


def clipboard_get() -> str:
    try:
        import pyperclip
        return pyperclip.paste() or ""
    except Exception:
        # 兜底:tkinter
        import tkinter
        r = tkinter.Tk()
        r.withdraw()
        try:
            return r.clipboard_get() or ""
        finally:
            r.destroy()


def clipboard_set(text: str) -> None:
    try:
        import pyperclip
        pyperclip.copy(text)
    except Exception:
        import tkinter
        r = tkinter.Tk()
        r.withdraw()
        try:
            r.clipboard_clear()
            r.clipboard_append(text)
            r.update()
        finally:
            r.destroy()


def media_control(action: str, times: int = 1) -> dict:
    import pyautogui
    key = MEDIA_KEYS.get(action)
    if not key:
        return {"ok": False, "error": f"未知媒体动作: {action}; 可用: {sorted(set(MEDIA_KEYS))}"}
    n = max(1, min(int(times or 1), 50))
    for _ in range(n):
        pyautogui.press(key)
    return {"ok": True, "action": action, "key": key, "times": n}


def list_visible_windows(limit: int = 50) -> list[dict]:
    from utils.desktop import get_all_visible_windows
    wins = get_all_visible_windows()
    out = []
    for w in wins[:limit]:
        out.append({
            "title": w.get("title", ""),
            "category": w.get("category", ""),
            "class_name": w.get("class_name", ""),
        })
    return out


def open_url(url: str) -> str:
    url = url.strip()
    if not url:
        raise ValueError("URL 为空")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return url


def lock_screen() -> None:
    ctypes.windll.user32.LockWorkStation()
