import ctypes
from ctypes import wintypes
from typing import Optional
from utils.logger import get_logger

logger = get_logger("desktop")

user32 = ctypes.windll.user32

GetForegroundWindow = user32.GetForegroundWindow
GetClassNameW = user32.GetClassNameW
GetWindowTextLengthW = user32.GetWindowTextLengthW
GetWindowTextW = user32.GetWindowTextW
WindowFromPoint = user32.WindowFromPoint
GetWindowRect = user32.GetWindowRect
EnumWindows = user32.EnumWindows
GetWindow = user32.GetWindow
IsWindowVisible = user32.IsWindowVisible
GetWindowThreadProcessId = user32.GetWindowThreadProcessId

GW_CHILD = 5

class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


CLASS_MAP = {
    "Chrome_WidgetWin_1": "浏览器",
    "MozillaWindowClass": "浏览器",
    "Chrome_WidgetWin_0": "浏览器",
    "IEFrame": "浏览器",
    "CabinetWClass": "文件管理器",
    "ExploreWClass": "文件管理器",
    "Shell_TrayWnd": "任务栏",
    "Progman": "桌面",
    "WorkerW": "桌面",
    "ApplicationFrameWindow": "UWP应用",
    "Windows.UI.Core.CoreWindow": "UWP应用",
    "Afx:00007FF": "Visual Studio",
    "Qt5152WindowIcon": "Qt应用",
    "WEBrick": "WebView应用",
}

TITLE_KEYWORDS = {
    "IDE": ["code", "vscode", "pycharm", "idea", "visual studio", "intellij", "webstorm", "sublime", "jetbrains"],
    "终端": ["cmd", "command prompt", "powershell", "terminal", "windowterminal", "git bash", "wsl"],
    "文档": ["word", "excel", "powerpoint", "onenote", "notepad", "记事本", "wordpad", "wps", "pdf", "acrobat"],
    "浏览器": ["chrome", "edge", "firefox", "safari", "opera", "brave"],
    "聊天": ["wechat", "微信", "qq", "钉钉", "slack", "discord", "telegram", "飞书"],
    "游戏": ["steam", "epic games", "origin"],
    "音乐": ["spotify", "网易云", "qq音乐", "foobar", "aimp"],
    "视频": ["bilibili", "youtube", "netflix", "potplayer", "vlc", "mpv"],
}

EXCLUDE_CLASSES = {
    "Shell_TrayWnd", "Progman", "WorkerW", "Shell_NotifyIcon",
}


def classify(title: str, class_name: str) -> str:
    cls = CLASS_MAP.get(class_name, "")
    if cls:
        return cls

    low_title = title.lower()
    for cat, keywords in TITLE_KEYWORDS.items():
        for kw in keywords:
            if kw in low_title:
                return cat

    if class_name:
        return f"其他应用"
    return "未知"


def _get_window_info(hwnd: int) -> Optional[dict]:
    if not IsWindowVisible(hwnd):
        return None

    rect = RECT()
    GetWindowRect(hwnd, ctypes.byref(rect))
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width < 80 or height < 60:
        return None

    class_buf = ctypes.create_unicode_buffer(256)
    GetClassNameW(hwnd, class_buf, 256)
    class_name = class_buf.value

    if class_name in EXCLUDE_CLASSES:
        return None

    title_len = GetWindowTextLengthW(hwnd)
    if title_len > 0:
        title_buf = ctypes.create_unicode_buffer(title_len + 1)
        GetWindowTextW(hwnd, title_buf, title_len + 1)
        title = title_buf.value
    else:
        title = ""

    if not title and class_name.startswith("Chrome_WidgetWin"):
        return None

    category = classify(title, class_name)

    return {
        "hwnd": hwnd,
        "title": title[:80],
        "class_name": class_name,
        "category": category,
        "rect": {"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom},
    }


def _rects_overlap(a: dict, b: dict) -> bool:
    ar = a["rect"]
    br = b["rect"]
    return not (ar["right"] < br["left"] or ar["left"] > br["right"]
                or ar["bottom"] < br["top"] or ar["top"] > br["bottom"])


def get_windows_near(center_x: int, center_y: int, radius: int = 500) -> list[dict]:
    """枚举所有可见窗口，返回与指定圆形区域重叠的窗口列表"""
    agent_rect = {
        "rect": {
            "left": center_x - radius,
            "top": center_y - radius,
            "right": center_x + radius,
            "bottom": center_y + radius,
        }
    }

    results = []
    seen_hwnds = set()

    def _enum_cb(hwnd, _):
        if hwnd in seen_hwnds:
            return True
        seen_hwnds.add(hwnd)

        info = _get_window_info(hwnd)
        if info and _rects_overlap(info, agent_rect):
            results.append(info)
        return True

    EnumWindows(EnumWindowsProc(_enum_cb), 0)

    results.sort(key=lambda w: w["rect"]["left"])
    return results


def get_all_visible_windows() -> list[dict]:
    results = []
    seen_hwnds = set()

    def _enum_cb(hwnd, _):
        if hwnd in seen_hwnds:
            return True
        seen_hwnds.add(hwnd)
        info = _get_window_info(hwnd)
        if info:
            results.append(info)
        return True

    EnumWindows(EnumWindowsProc(_enum_cb), 0)
    results.sort(key=lambda w: w["rect"]["left"])
    return results


def capture_region(left: int, top: int, width: int, height: int) -> Optional[str]:
    """截取屏幕区域，返回 base64 JPEG 字符串"""
    try:
        import pyautogui
        import base64
        from io import BytesIO
        img = pyautogui.screenshot(region=(left, top, width, height))
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=70)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as e:
        logger.warning("capture_region failed: %s", e)
        return None