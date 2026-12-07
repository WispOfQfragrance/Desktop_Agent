import asyncio
import json
import websockets
from utils.logger import get_logger

logger = get_logger("ws_server")


class WSServer:
    def __init__(self, port: int = 8765):
        self.port = port
        self.client: websockets.WebSocketServerProtocol | None = None
        self._server: websockets.WebSocketServer | None = None
        self._message_handler = None

    def set_message_handler(self, handler) -> None:
        self._message_handler = handler

    async def start(self) -> None:
        self._server = await websockets.serve(
            self._handler, "127.0.0.1", self.port
        )
        logger.info("WebSocket server started on ws://127.0.0.1:%d", self.port)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()
        logger.info("WebSocket server stopped")

    async def _handler(self, ws: websockets.WebSocketServerProtocol) -> None:
        if self.client:
            try:
                await self.client.close()
            except Exception:
                pass
        self.client = ws
        logger.info("Client connected")
        try:
            async for message in ws:
                try:
                    msg = json.loads(message)
                    if self._message_handler:
                        await self._message_handler(msg)
                except json.JSONDecodeError as e:
                    logger.warning("Invalid JSON: %s", e)
        except websockets.exceptions.ConnectionClosed:
            logger.info("Client disconnected")
        finally:
            if self.client == ws:
                self.client = None

    async def send(self, msg: dict) -> None:
        if not self.client:
            return
        try:
            await self.client.send(json.dumps(msg, ensure_ascii=False))
        except Exception as e:
            logger.warning("WS send failed: %s", e)
            self.client = None