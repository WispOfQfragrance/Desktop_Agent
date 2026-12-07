import asyncio
import sys
import time
import yaml
import queue
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from utils.logger import get_logger
from utils.screen import get_screen_size
from comm.ws_server import WSServer
from perception.camera import Camera
from perception.hand_tracker import HandTracker
from perception.gesture_state import GestureState
from agent.orchestrator import Orchestrator

logger = get_logger("main")


def load_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


async def main() -> None:
    config_path = Path(__file__).resolve().parent / "config.yaml"
    config = load_config(str(config_path))
    logger.info("Config loaded from %s", config_path)

    screen_w, screen_h = get_screen_size()
    logger.info("Screen size: %dx%d", screen_w, screen_h)

    ws_port = config.get("ws_port", 8765)
    ws = WSServer(port=ws_port)

    orchestrator = Orchestrator(ws, config)
    ws.set_message_handler(orchestrator.on_ws_message)

    camera = Camera(
        camera_index=config.get("camera_index", 0),
        show_preview=config.get("show_preview", False),
    )
    tracker = HandTracker()
    gesture = GestureState(config, (screen_w, screen_h))

    await ws.start()
    camera.start()
    logger.info("Backend ready. Starting perception loop...")

    frame_queue: queue.Queue = queue.Queue(maxsize=2)

    def _camera_producer():
        while True:
            frame = camera.read()
            if frame is not None:
                try:
                    frame_queue.get_nowait()
                except queue.Empty:
                    pass
                frame_queue.put_nowait(frame)
            time.sleep(0.005)

    producer_thread = threading.Thread(target=_camera_producer, daemon=True)
    producer_thread.start()

    try:
        while True:
            try:
                frame = frame_queue.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.01)
                continue

            hand = tracker.process(frame)
            event = gesture.update(hand)

            if event:
                try:
                    await orchestrator.on_gesture_event(event)
                except Exception as e:
                    logger.error("Gesture event handler error: %s", e)

            await asyncio.sleep(0.005)

    except KeyboardInterrupt:
        logger.info("Shutting down...")
    finally:
        camera.stop()
        await ws.stop()


if __name__ == "__main__":
    asyncio.run(main())