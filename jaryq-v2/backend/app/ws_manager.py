import asyncio
import json
from typing import Set, Dict, Any
from fastapi import WebSocket


class ConnectionManager:
    """Менеджер защищённых WebSocket-подключений для live-обновления карты, тревог и прогресса команд."""

    def __init__(self):
        self.active_connections: Set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        async with self._lock:
            self.active_connections.add(websocket)

    async def disconnect(self, websocket: WebSocket):
        async with self._lock:
            self.active_connections.discard(websocket)

    async def broadcast(self, event_type: str, payload: Dict[str, Any]):
        if not self.active_connections:
            return
        msg = json.dumps({"type": event_type, "data": payload}, ensure_ascii=False, default=str)
        conns = list(self.active_connections)

        async def _send_one(ws: WebSocket):
            try:
                await asyncio.wait_for(ws.send_text(msg), timeout=5.0)
                return None
            except Exception:
                return ws

        results = await asyncio.gather(*(_send_one(ws) for ws in conns), return_exceptions=False)
        dead = [ws for ws in results if ws is not None]
        if dead:
            async with self._lock:
                for ws in dead:
                    self.active_connections.discard(ws)


ws_manager = ConnectionManager()
