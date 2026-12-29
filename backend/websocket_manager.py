"""Multi-client WebSocket connection manager for real-time LAN synchronization."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class WebSocketManager:
    """Tracks connected dispenser and caregiver dashboard clients and broadcasts snapshots."""

    def __init__(self) -> None:
        self._connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.append(websocket)
        logger.info("WebSocket client connected (total=%d).", len(self._connections))

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self._connections:
            self._connections.remove(websocket)
            logger.info("WebSocket client disconnected (total=%d).", len(self._connections))

    async def broadcast(self, message: Dict[str, Any]) -> None:
        encoded = json.dumps(message, ensure_ascii=False, separators=(",", ":"))

        async def send(ws):
            try:
                await asyncio.wait_for(ws.send_text(encoded), timeout=2)
            except Exception:
                logger.warning("Dropping an unresponsive WebSocket client")
                self.disconnect(ws)
                try:
                    await asyncio.wait_for(ws.close(code=1013), timeout=1)
                except Exception:
                    logger.debug("Socket already closed", exc_info=True)

        await asyncio.gather(*(send(ws) for ws in list(self._connections)))

    @property
    def client_count(self) -> int:
        return len(self._connections)
