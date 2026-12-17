"""摄像头拍照 — OpenCV VideoCapture,Windows 下支持中文路径保存。

注意:部分环境下,位于项目工作区内的 venv python 打开 DirectShow 摄像头会被系统拒绝
(同样的 cv2 在系统基础 Python 或其他目录的 venv 下可正常打开)。
因此先尝试当前进程内拍照,失败时自动用基础 Python(sys.base_prefix)在独立进程里拍照。
"""
from __future__ import annotations
import json
import subprocess
import sys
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
        import time as _t
        deadline = _t.time() + 3.0
        reads = 0
        while reads < 10 and _t.time() < deadline:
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


def _base_python() -> Path | None:
    """获取 venv 对应的基础 Python 解释器(不在工作区内的那个)。"""
    candidates: list[Path] = []
    try:
        candidates.append(Path(sys._base_executable))  # type: ignore[attr-defined]
    except Exception:
        pass
    try:
        candidates.append(Path(sys.base_prefix) / "python.exe")
    except Exception:
        pass
    for c in candidates:
        try:
            if c.exists() and c.resolve() != Path(sys.executable).resolve():
                return c
        except Exception:
            pass
    return None


def _capture_via_subprocess(path: str, index: int, first_err: Exception) -> dict:
    """用基础 Python 启动独立进程拍照,绕过 venv 解释器路径导致的摄像头权限问题。"""
    base_py = _base_python()
    if base_py is None:
        raise first_err
    worker = Path(__file__).resolve().parent.parent / "_camera_worker.py"
    if not worker.exists():
        raise first_err

    site_dirs: list[str] = []
    sp = Path(sys.prefix) / "Lib" / "site-packages"
    if sp.exists():
        site_dirs.append(str(sp))
    try:
        import site
        for s in site.getsitepackages():
            if s not in site_dirs:
                site_dirs.append(s)
    except Exception:
        pass

    cmd = [str(base_py), "-S", str(worker), str(path), str(index)] + site_dirs
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except Exception as e:
        raise RuntimeError(f"{first_err}; 独立进程拍照失败: {e}")

    for line in reversed((proc.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
                if data.get("ok"):
                    return {
                        "path": data["path"],
                        "width": data["width"],
                        "height": data["height"],
                    }
                last_err = data.get("error")
                raise RuntimeError(f"{first_err}; 独立进程: {last_err}")
            except RuntimeError:
                raise
            except Exception:
                pass

    err_lines = (proc.stderr or "").strip().splitlines()
    detail = err_lines[-1] if err_lines else f"exit={proc.returncode}"
    raise RuntimeError(f"{first_err}; 独立进程也失败: {detail}")


def capture_frame(path: str, index: int = 0) -> dict:
    """打开摄像头抓一帧保存到 path。返回 {path, width, height}。"""
    try:
        return _capture_inprocess(path, index)
    except Exception as e:
        logger.warning("in-process camera failed: %s; retry via base python", e)
        return _capture_via_subprocess(path, index, e)
