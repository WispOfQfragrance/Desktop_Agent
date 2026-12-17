"""摄像头独立诊断脚本:对比主线程 / 子线程、各后端打开摄像头的结果。

运行:
    .\.venv\Scripts\python.exe backend\_camera_diag.py
"""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
HERE = Path(__file__).resolve().parent


def init_com():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.ole32.CoInitializeEx(None, 0)
        except Exception as e:
            print("  CoInitializeEx failed:", e)


def try_backends(label: str, index: int = 0) -> bool:
    import cv2
    print(f"--- [{label}] cv2={cv2.__version__} index={index} ---")
    backends = [("default", None)]
    if sys.platform == "win32":
        backends += [("DSHOW", cv2.CAP_DSHOW), ("MSMF", cv2.CAP_MSMF)]

    for name, backend in backends:
        try:
            cap = cv2.VideoCapture(index) if backend is None else cv2.VideoCapture(index, backend)
            opened = cap.isOpened()
            print(f"  [{label}] {name}: opened={opened}")
            if opened:
                ok, frame = cap.read()
                shape = None if frame is None else frame.shape
                print(f"    read ok={ok} frame={shape}")
                if ok and frame is not None:
                    out = HERE / f"camera_diag_{label}_{name}.jpg"
                    ok_enc, buf = cv2.imencode(".jpg", frame)
                    if ok_enc:
                        buf.tofile(str(out))
                        print(f"    saved: {out}")
                    cap.release()
                    return True
            cap.release()
        except Exception as e:
            print(f"  [{label}] {name}: EXCEPTION {e}")
    return False


def main():
    try:
        from pygrabber.dshow_graph import FilterGraph
        print("pygrabber devices:", FilterGraph().get_input_devices())
    except Exception as e:
        print("pygrabber not available:", e)

    print("=== 1) 主线程 ===")
    try_backends("main")

    print("=== 2) 子线程(不初始化 COM) ===")
    t = threading.Thread(target=try_backends, args=("thread_no_com",))
    t.start()
    t.join()

    print("=== 3) 子线程(初始化 COM) ===")

    def _run():
        init_com()
        try_backends("thread_com")

    t2 = threading.Thread(target=_run)
    t2.start()
    t2.join()


if __name__ == "__main__":
    main()
