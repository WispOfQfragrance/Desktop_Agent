"""run_app.py — 一键启动器。

做四件事:
  1. QThread 里跑 FastAPI uvicorn 后端
  2. 主线程起 PyQt5 QApplication
  3. 后端 ready 后起 AgentWindow(宠物) + SettingsWindow(设置)
  4. 宠物的齿轮按钮 → 唤起同一个 SettingsWindow 实例

用法: python run_app.py
"""

from __future__ import annotations
import asyncio
import os
import sys
import signal
from pathlib import Path

# 必须在导入 QtWebEngine / 创建 QApplication 之前设置:
# 避免在管理员或受限终端环境下 Chromium 渲染进程因沙箱问题启动失败(表现为页面空白)
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PyQt5.QtCore import QThread, pyqtSignal, Qt, QCoreApplication
from PyQt5.QtWidgets import QApplication

from utils.logger import get_logger
from main import load_config, save_config
from persona.manager import PersonaManager
from memory.store import MemoryStore
from providers.factory import make_provider
from webapi.server import serve
from agent.orchestrator import Orchestrator
from settings_window import SettingsWindow

logger = get_logger("run_app")


class BackendThread(QThread):
    """在 QThread 里跑 asyncio + uvicorn。"""

    started_ok = pyqtSignal(int)   # 端口
    failed = pyqtSignal(str)

    def __init__(self, backend_dir: Path):
        super().__init__()
        self.backend_dir = backend_dir

    async def _run(self) -> None:
        backend_dir = self.backend_dir
        config_path = backend_dir / "config.yaml"
        data_dir = backend_dir / "data"
        data_dir.mkdir(exist_ok=True)

        config = load_config(config_path)
        port = config.get("ws_port", 8765)
        try:
            from agent import live2d as live2d_mod
            live2d_mod.bind_config(config)
        except Exception:
            pass
        try:
            from agent import serial_control as serial_mod
            serial_mod.bind_config(config)
            serial_mod.start()
        except Exception as e:
            logger.warning("Start serial control failed: %s", e)

        state_ref: dict = {
            "state": "DORMANT",
            "ws_connected": False,
            "ws_queue": asyncio.Queue(),
            "session_id": None,
        }

        persona_mgr = PersonaManager(data_dir)
        memory = MemoryStore(data_dir / "agent.db")
        provider = make_provider(config)

        # 重启后恢复上一个有内容的会话,保留对话上下文
        state_ref["session_id"] = (
            memory.latest_session(persona_mgr.current.id)
            or memory.open_session(persona_mgr.current.id)
        )

        console_dir = backend_dir / "console"
        app, http_server = await serve(config, persona_mgr, memory, state_ref, provider,
                                       port=port, console_dir=console_dir)
        ws_send = app.state.ws_send
        on_config_change = lambda: save_config(config, config_path)
        app.state.on_config_change = on_config_change

        orchestrator = Orchestrator(
            ws_send, config,
            persona_mgr=persona_mgr,
            memory=memory,
            provider=provider,
            session_id=state_ref["session_id"],
        )

        self.started_ok.emit(port)
        logger.info("Backend ready on port %d", port)

        try:
            while True:
                try:
                    msg = state_ref["ws_queue"].get_nowait()
                    await orchestrator.on_ws_message(msg)
                except asyncio.QueueEmpty:
                    pass
                if orchestrator.state != state_ref.get("state"):
                    state_ref["state"] = orchestrator.state
                await asyncio.sleep(0.01)
        except asyncio.CancelledError:
            pass
        finally:
            await http_server.shutdown()
            memory.close()

    def run(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as e:
            logger.exception("Backend crashed: %s", e)
            self.failed.emit(str(e))


def main() -> None:
    backend_dir = Path(__file__).resolve().parent

    # 单实例保护:避免两个实例抢 8765 端口和 QtWebEngine 缓存,导致模型空白
    try:
        import socket
        _port = int(load_config(backend_dir / "config.yaml").get("ws_port", 8765))
        _probe = socket.socket()
        _probe.settimeout(0.3)
        _busy = _probe.connect_ex(("127.0.0.1", _port)) == 0
        _probe.close()
        if _busy:
            print(f"MyAgent 已在运行(端口 {_port}),请先关闭已有实例再启动。", flush=True)
            return
    except Exception:
        pass

    backend = BackendThread(backend_dir)

    # ---------- PyQt ----------
    # QWebEngine(Live2D 宠物 / 设置窗口)要求先共享 OpenGL 上下文
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    # 单一实例,全局共享(等后端 ready 后再加载页面,否则 WebEngine 会拿到空页面)
    settings_win = SettingsWindow(autoload=False)

    # 延迟 import:避免循环依赖,也让 run_app.py 能单独起
    from frontend_win import AgentWindow, setup_global_hotkeys
    agent_win = AgentWindow(settings_win)
    agent_win.show()
    setup_global_hotkeys(agent_win)

    # 让 switch_live2d 工具切换皮肤后通知桌宠立即重载
    try:
        from agent import live2d as live2d_mod
        live2d_mod.set_switch_callback(
            lambda folder, model_file: agent_win.live2d_skin_changed.emit(folder, model_file)
        )
    except Exception as e:
        logger.warning("Register Live2D switch callback failed: %s", e)

    # 串口命令 -> 主线程执行语音输入 / 关闭 AI(换装直接走 live2d.switch_model)
    try:
        from agent import serial_control as serial_mod
        serial_mod.set_action_callback(lambda action: agent_win.serial_action.emit(action))
        app.aboutToQuit.connect(serial_mod.stop)
    except Exception as e:
        logger.warning("Register serial action callback failed: %s", e)

    # ---------- Signals ----------
    def on_started(port: int) -> None:
        logger.info("Backend ready on :%d — Agent is live", port)
        # 后端 ready 后再加载页面,避免 WebEngine 拿到空页面
        agent_win.reload_live2d()
        settings_win.load()
        settings_win.show()
        settings_win.raise_()

    def on_failed(err: str) -> None:
        logger.error("Backend failed: %s", err)

    # 先连信号再启动后端线程,避免 started_ok 信号丢失
    backend.started_ok.connect(on_started)
    backend.failed.connect(on_failed)
    backend.start()

    signal.signal(signal.SIGINT, lambda *_: app.quit())
    signal.signal(signal.SIGTERM, lambda *_: app.quit())

    rc = app.exec_()

    if backend.isRunning():
        backend.terminate()
        backend.wait(3000)

    sys.exit(rc)


if __name__ == "__main__":
    main()
