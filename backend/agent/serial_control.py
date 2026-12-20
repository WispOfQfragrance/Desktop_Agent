"""串口控制服务 — 通过串口输入命令控制桌宠。

协议(按行发送，以 \\r\\n 或 \\n 结尾，UTF-8 / GBK 文本均可):
  PING                     → 返回 PONG
  HELP / 帮助              → 返回命令列表
  SKIN <皮肤名> / 换装 ... → 切换 Live2D 皮肤，如: SKIN 胡桃 / SKIN 大肥鱼
  SKIN / SKIN NEXT         → 切换到下一套皮肤
  VOICE / 语音             → 唤起 / 停止语音输入
  CLOSE / 关闭             → 关闭 AI

配置(backend/config.yaml，支持在设置窗口"习惯 → 串口控制"中修改，保存后立即生效):
  serial_enabled: false
  serial_port: COM3
  serial_baud: 115200

说明: 服务运行在后台守护线程中，每秒检查配置；串口断开后会自动重连。
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from utils.logger import get_logger

logger = get_logger("serial")

HELP_TEXT = "SKIN <皮肤名|NEXT> | VOICE | CLOSE | PING | HELP"

_config: dict = {}
_action_cb: Optional[Callable[[str], None]] = None

_status_lock = threading.Lock()
_status = {
    "connected": False,
    "port": "",
    "baud": 0,
    "last_error": "",
}

_io_lock = threading.Lock()
_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()


def bind_config(cfg: dict) -> None:
    """绑定运行中的 config 字典(设置页保存后同一对象会被更新)。"""
    global _config
    _config = cfg


def set_action_callback(cb: Callable[[str], None]) -> None:
    """注册需要 Qt 主线程执行的动作回调: cb("voice" | "close")。"""
    global _action_cb
    _action_cb = cb


def _set_status(connected: bool, port: str, baud: int, error: str = "") -> None:
    with _status_lock:
        _status["connected"] = bool(connected)
        _status["port"] = port
        _status["baud"] = int(baud)
        _status["last_error"] = error or ""


def list_available_ports() -> list[dict]:
    """列出本机可用串口(供设置页展示)。"""
    try:
        from serial.tools import list_ports
        return [
            {"device": p.device, "description": p.description or ""}
            for p in list_ports.comports()
        ]
    except Exception:
        return []


def get_status() -> dict:
    cfg = _config or {}
    enabled = bool(cfg.get("serial_enabled", False))
    port = str(cfg.get("serial_port", "") or "").strip()
    try:
        baud = int(cfg.get("serial_baud", 115200) or 115200)
    except (TypeError, ValueError):
        baud = 115200
    with _status_lock:
        snap = dict(_status)
    same_port = snap["port"] == port and snap["baud"] == baud
    return {
        "enabled": enabled,
        "port": port,
        "baud": baud,
        "connected": bool(enabled and same_port and snap["connected"]),
        "last_error": snap["last_error"] if same_port else "",
        "available_ports": list_available_ports(),
    }


def _decode_line(raw: bytes) -> str:
    text = ""
    for enc in ("utf-8", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        text = raw.decode("utf-8", errors="ignore")
    return text.replace("\x00", "").strip()


def handle_command(line: str) -> str:
    """解析并执行一条串口命令，返回响应文本(也会回写到串口)。"""
    raw = (line or "").strip()
    if not raw:
        return ""
    parts = raw.split(None, 1)
    op = parts[0].upper()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if op == "PING":
        return "PONG"

    if op in ("HELP", "?", "帮助"):
        return f"OK HELP {HELP_TEXT}"

    if op in ("SKIN", "L2D", "DRESS", "换装", "皮肤", "换肤"):
        query = arg
        if query.strip().upper() in ("", "NEXT", "下一个", "下一套"):
            query = "next"
        try:
            from agent import live2d as live2d_mod
            res = live2d_mod.switch_model(query)
        except Exception as e:
            return f"ERR SKIN_FAILED {e}"
        if res.get("ok"):
            return f"OK SKIN {res.get('name', '')} ({res.get('folder', '')})"
        return f"ERR {res.get('error', '切换皮肤失败')}"

    if op in ("VOICE", "MIC", "语音", "语音输入", "录音"):
        if _action_cb is None:
            return "ERR NO_GUI"
        try:
            _action_cb("voice")
            return "OK VOICE"
        except Exception as e:
            return f"ERR VOICE_FAILED {e}"

    if op in ("CLOSE", "QUIT", "EXIT", "关闭", "退出"):
        if _action_cb is None:
            return "ERR NO_GUI"
        try:
            _action_cb("close")
            return "OK CLOSE"
        except Exception as e:
            return f"ERR CLOSE_FAILED {e}"

    return f"ERR UNKNOWN {op} (发送 HELP 查看命令)"


def _write_line(ser, text: str) -> None:
    with _io_lock:
        try:
            ser.write((text + "\r\n").encode("utf-8"))
            ser.flush()
        except Exception as e:
            logger.warning("Serial write failed: %s", e)


def _open_serial(port: str, baud: int):
    import serial
    return serial.Serial(port=port, baudrate=baud, timeout=0.2, write_timeout=1.0)


def _loop() -> None:
    ser = None
    cur = (False, "", 0)
    retry_after = 0.0
    while not _stop_event.is_set():
        cfg = _config or {}
        enabled = bool(cfg.get("serial_enabled", False))
        port = str(cfg.get("serial_port", "") or "").strip()
        try:
            baud = int(cfg.get("serial_baud", 115200) or 115200)
        except (TypeError, ValueError):
            baud = 115200
        target = (enabled and bool(port), port, baud)

        if target != cur:
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
            cur = target
            retry_after = 0.0
            _set_status(False, port, baud, "")
            if not target[0]:
                logger.info("Serial control disabled")
                _stop_event.wait(0.25)
                continue
            logger.info("Serial control enabled: %s @ %s", port, baud)

        if ser is None:
            if not enabled or not port:
                _stop_event.wait(0.25)
                continue
            if time.time() < retry_after:
                _stop_event.wait(0.2)
                continue
            try:
                ser = _open_serial(port, baud)
                _set_status(True, port, baud, "")
                logger.info("Serial control connected: %s @ %s", port, baud)
            except Exception as e:
                _set_status(False, port, baud, str(e))
                logger.warning("Serial open failed (%s@%s): %s", port, baud, e)
                retry_after = time.time() + 3.0
                _stop_event.wait(0.25)
                continue

        try:
            raw = ser.readline()
            if raw:
                line = _decode_line(raw)[:256]
                if line:
                    logger.info("Serial command: %s", line)
                    resp = handle_command(line)
                    if resp and ser is not None and getattr(ser, "is_open", True):
                        _write_line(ser, resp)
        except Exception as e:
            logger.warning("Serial read failed: %s", e)
            _set_status(False, port, baud, str(e))
            try:
                if ser is not None:
                    ser.close()
            except Exception:
                pass
            ser = None
            retry_after = time.time() + 2.0
            _stop_event.wait(0.25)

    if ser is not None:
        try:
            ser.close()
        except Exception:
            pass
    _set_status(False, "", 0, "")


def start() -> None:
    """启动串口服务线程(幂等)。"""
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop_event.clear()
    _thread = threading.Thread(target=_loop, name="serial-control", daemon=True)
    _thread.start()


def stop() -> None:
    """停止串口服务线程。"""
    _stop_event.set()
