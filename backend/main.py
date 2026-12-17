"""Desktop_Agent backend main — 整合所有模块。

启动顺序:
  1. 加载 config.yaml
  2. 初始化 PersonaManager / MemoryStore / Provider
  3. 开 HTTP+WS ASGI (FastAPI)
  4. 主循环处理 WS 消息队列(宠物窗口)
"""

from __future__ import annotations
import asyncio
import sys
import yaml
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from utils.logger import get_logger
from persona.manager import PersonaManager
from memory.store import MemoryStore
from providers.factory import make_provider
from webapi.server import serve
from agent.orchestrator import Orchestrator

logger = get_logger("main")


def load_config(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def save_config(config: dict, path: Path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)


async def main() -> None:
    backend_dir = Path(__file__).resolve().parent
    config_path = backend_dir / "config.yaml"
    data_dir = backend_dir / "data"
    data_dir.mkdir(exist_ok=True)

    # ---------- config ----------
    config = load_config(config_path)
    logger.info("Config loaded from %s", config_path)

    # ---------- state ----------
    state_ref: dict = {
        "state": "DORMANT",
        "ws_connected": False,
        "ws_queue": asyncio.Queue(),     # WS 消息 → orchestrator
        "session_id": None,
    }

    # ---------- persona / memory / provider ----------
    persona_mgr = PersonaManager(data_dir)
    memory = MemoryStore(data_dir / "agent.db")
    provider = make_provider(config)
    logger.info("LLM provider: %s", provider.name)

    state_ref["session_id"] = (
        memory.latest_session(persona_mgr.current.id)
        or memory.open_session(persona_mgr.current.id)
    )
    logger.info("Using session %d for persona %s", state_ref["session_id"], persona_mgr.current.id)

    # ---------- HTTP+WS ----------
    port = config.get("ws_port", 8765)
    console_dir = backend_dir / "console"
    app, http_server = await serve(config, persona_mgr, memory, state_ref, provider,
                                   port=port, console_dir=console_dir)

    ws_send = app.state.ws_send

    def on_config_change() -> None:
        try:
            save_config(config, config_path)
            logger.info("Config saved to %s", config_path)
        except Exception as e:
            logger.error("Failed to save config: %s", e)

    app.state.on_config_change = on_config_change  # type: ignore[attr-defined]

    # ---------- orchestrator ----------
    orchestrator = Orchestrator(
        ws_send, config,
        persona_mgr=persona_mgr,
        memory=memory,
        provider=provider,
        session_id=state_ref["session_id"],
    )

    # ---------- main loop ----------
    logger.info("Backend ready. Listening on http://127.0.0.1:%d", port)
    try:
        while True:
            try:
                msg = state_ref["ws_queue"].get_nowait()
                await orchestrator.on_ws_message(msg)
            except asyncio.QueueEmpty:
                pass

            # 同步 state → state_ref(给 /api/status 用)
            if orchestrator.state != state_ref.get("state"):
                state_ref["state"] = orchestrator.state

            await asyncio.sleep(0.01)

    except KeyboardInterrupt:
        logger.info("Shutting down...")
    finally:
        await http_server.shutdown()
        memory.close()


if __name__ == "__main__":
    asyncio.run(main())
