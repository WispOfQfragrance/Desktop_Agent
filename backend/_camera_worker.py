"""独立解释器摄像头拍照 worker(由 agent/camera.py 通过基础 Python 调用)。

用法: python -S _camera_worker.py <输出图片路径> <摄像头索引> <site-packages 目录...>
最后一行 stdout 输出 JSON: {"ok": true, "path": ..., "width": ..., "height": ...}
"""
import json
import sys
from pathlib import Path

path = sys.argv[1] if len(sys.argv) > 1 else ""
index = int(sys.argv[2]) if len(sys.argv) > 2 else 0

for site_dir in reversed(sys.argv[3:]):
    if site_dir and Path(site_dir).exists():
        sys.path.insert(0, site_dir)

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

try:
    from agent.camera import _capture_inprocess
    info = _capture_inprocess(path, index)
    print(json.dumps({"ok": True, **info}, ensure_ascii=False))
except Exception as e:
    print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
