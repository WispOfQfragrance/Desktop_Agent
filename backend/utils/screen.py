import ctypes
import pyautogui
from utils.logger import get_logger

logger = get_logger("screen")


def get_screen_size() -> tuple[int, int]:
    try:
        import screeninfo
        monitors = screeninfo.get_monitors()
        if monitors:
            width = max(m.x + m.width for m in monitors)
            height = max(m.y + m.height for m in monitors)
            return width, height
    except Exception as e:
        logger.warning("screeninfo unavailable: %s", e)

    try:
        return pyautogui.size()
    except Exception as e:
        logger.warning("pyautogui.size failed: %s", e)
        user32 = ctypes.windll.user32
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def get_dpi_scale() -> float:
    try:
        hwnd = ctypes.windll.user32.GetDesktopWindow()
        hdc = ctypes.windll.user32.GetDC(hwnd)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)
        ctypes.windll.user32.ReleaseDC(hwnd, hdc)
        return dpi / 96.0
    except Exception:
        return 1.0