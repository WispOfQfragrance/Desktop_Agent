"""摄像头拍照 — OpenCV VideoCapture,Windows 下支持中文路径保存。

统一在当前 .venv Python 进程内打开摄像头,不再调用系统基础 Python。
"""
from __future__ import annotations
import sys
import time
from pathlib import Path
from utils.logger import get_logger

logger = get_logger("camera")


def _init_com() -> None:
    """在工作线程里打开摄像头前初始化 COM(OpenCV Windows 后端依赖)。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        # COINIT_MULTITHREADED = 0; 已初始化过会返回 S_FALSE / RPC_E_CHANGED_MODE,忽略即可
        ctypes.windll.ole32.CoInitializeEx(None, 0)
    except Exception as e:
        logger.warning("CoInitializeEx failed: %s", e)


def _capture_inprocess(path: str, index: int = 0) -> dict:
    """在当前进程内打开摄像头抓一帧保存到 path。"""
    try:
        import cv2
    except ImportError:
        raise RuntimeError("opencv-python 未安装,请执行: pip install opencv-python")

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)

    _init_com()

    # 优先默认后端(与直接 cv2.VideoCapture(index) 一致),失败再尝试 DSHOW / MSMF
    backends = [None]
    if sys.platform == "win32":
        backends += [cv2.CAP_DSHOW, cv2.CAP_MSMF]

    cap = None
    for backend in backends:
        c = None
        try:
            c = cv2.VideoCapture(int(index)) if backend is None else cv2.VideoCapture(int(index), backend)
            if c.isOpened():
                cap = c
                break
            c.release()
        except Exception:
            try:
                if c is not None:
                    c.release()
            except Exception:
                pass
    if cap is None:
        raise RuntimeError(f"无法打开摄像头 index={index}(可能被占用或不存在)")

    try:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        frame = None
        # 预热几帧(最多约 3 秒),让曝光稳定并兼容慢启动的摄像头
        deadline = time.time() + 3.0
        reads = 0
        while reads < 10 and time.time() < deadline:
            ok, f = cap.read()
            reads += 1
            if ok and f is not None:
                frame = f
    finally:
        cap.release()

    if frame is None:
        raise RuntimeError("摄像头没有返回画面")

    ext = p.suffix.lower() or ".jpg"
    ok, buf = cv2.imencode(ext if ext in (".jpg", ".jpeg", ".png") else ".jpg", frame)
    if not ok:
        raise RuntimeError("图片编码失败")
    buf.tofile(str(p))

    h, w = frame.shape[:2]
    return {"path": str(p.resolve()), "width": int(w), "height": int(h)}


def capture_frame(path: str, index: int = 0) -> dict:
    """打开摄像头抓一帧保存到 path。返回 {path, width, height}。"""
    logger.info("Capturing camera frame with %s (index=%s)", sys.executable, index)
    return _capture_inprocess(path, index)
