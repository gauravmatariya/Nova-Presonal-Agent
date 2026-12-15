"""
NOVA Real-Time Sync Engine — Module 6
══════════════════════════════════════════════════════════════════
WebSocket broadcast engine that streams Nova's every action to
the Antigravity frontend in real-time.

WebSocket endpoint: ws://localhost:8000/ws/nova-status

Event types emitted:
  NOVA_THINKING    — Nova is planning/thinking
  STEP_START       — A step is beginning (with description)
  STEP_DONE        — A step completed successfully
  STEP_ERROR       — A step failed (with error, will self-correct)
  BROWSER_ACTION   — Nova is doing something in Chrome
  VAULT_ACCESS     — Nova is reading/writing secure memory
  VOICE_SPEAK      — Nova is about to say something
  TASK_COMPLETE    — Full task finished
  TASK_FAILED      — Task failed after max retries
  HEARTBEAT        — Keep-alive ping every 30s

Usage (from any module):
    from modules.realtime_sync import nova_broadcast
    nova_broadcast("STEP_START", {"message": "Creating folder on Desktop..."})
    nova_broadcast("STEP_DONE",  {"message": "✓ Folder created"})
"""

import json
import asyncio
import logging
import threading
import time
from datetime import datetime
from typing import Set, Dict, Any, Optional
from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger("nova.realtime_sync")


# ══════════════════════════════════════════════════════════════════
# CONNECTION MANAGER — Thread-safe WebSocket pool
# ══════════════════════════════════════════════════════════════════

class NovaConnectionManager:
    """
    Manages all active WebSocket connections to the frontend.
    Thread-safe: background threads can call nova_broadcast() safely.
    """

    def __init__(self):
        self._active_connections: Set[WebSocket] = set()
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._event_log: list = []        # Last 200 events (for page reload recovery)
        self._max_log = 200

    def set_loop(self, loop: asyncio.AbstractEventLoop):
        """Store the running event loop (called on FastAPI startup)."""
        self._loop = loop

    async def connect(self, websocket: WebSocket):
        """Accept a new frontend WebSocket connection."""
        await websocket.accept()
        with self._lock:
            self._active_connections.add(websocket)
        logger.info(f"[WS] New connection. Total: {len(self._active_connections)}")

        # Replay last 20 events so the UI catches up after page reload
        recent = self._event_log[-20:]
        for event in recent:
            try:
                await websocket.send_text(json.dumps(event))
            except Exception:
                break

    def disconnect(self, websocket: WebSocket):
        """Remove a disconnected WebSocket."""
        with self._lock:
            self._active_connections.discard(websocket)
        logger.info(f"[WS] Disconnected. Total: {len(self._active_connections)}")

    def broadcast_sync(self, event_type: str, data: Dict[str, Any]):
        """
        Thread-safe broadcast — called from synchronous background threads.
        Schedules the async send on the stored event loop.
        """
        event = self._build_event(event_type, data)
        self._log_event(event)

        if self._loop is None or self._loop.is_closed():
            logger.debug(f"[WS] No loop — event dropped: {event_type}")
            return

        # Schedule coroutine on the event loop from a non-async thread
        future = asyncio.run_coroutine_threadsafe(
            self._broadcast_all(json.dumps(event)),
            self._loop
        )
        # Non-blocking — we don't wait for it
        try:
            future.result(timeout=2.0)
        except Exception as e:
            logger.debug(f"[WS] Broadcast timeout: {e}")

    async def broadcast_async(self, event_type: str, data: Dict[str, Any]):
        """Async broadcast — called from async FastAPI routes."""
        event = self._build_event(event_type, data)
        self._log_event(event)
        await self._broadcast_all(json.dumps(event))

    async def _broadcast_all(self, message: str):
        """Send a message to all connected clients, removing dead ones."""
        dead: Set[WebSocket] = set()
        with self._lock:
            connections = set(self._active_connections)

        for ws in connections:
            try:
                await ws.send_text(message)
            except Exception:
                dead.add(ws)

        if dead:
            with self._lock:
                self._active_connections -= dead

    def _build_event(self, event_type: str, data: Dict[str, Any]) -> Dict:
        return {
            "event": event_type,
            "data": data,
            "timestamp": datetime.now().isoformat(),
            "ts_ms": int(time.time() * 1000),
        }

    def _log_event(self, event: Dict):
        self._event_log.append(event)
        if len(self._event_log) > self._max_log:
            self._event_log = self._event_log[-self._max_log:]

    @property
    def connection_count(self) -> int:
        with self._lock:
            return len(self._active_connections)


# ── Singleton ──────────────────────────────────────────────────────
_manager = NovaConnectionManager()


def get_connection_manager() -> NovaConnectionManager:
    return _manager


# ══════════════════════════════════════════════════════════════════
# PUBLIC API — Simple one-liner broadcast for all modules
# ══════════════════════════════════════════════════════════════════

def nova_broadcast(event_type: str, data: Dict[str, Any] = None):
    """
    Broadcast a Nova status event to all connected frontends.

    Call this from ANY module (sync or async) to update the UI.

    Args:
        event_type: One of NOVA_THINKING, STEP_START, STEP_DONE,
                    STEP_ERROR, BROWSER_ACTION, VAULT_ACCESS,
                    VOICE_SPEAK, TASK_COMPLETE, TASK_FAILED
        data: Dict with at minimum {"message": "..."}, optionally
              {"step": 1, "total": 5, "details": "..."}

    Example:
        nova_broadcast("STEP_START", {"message": "Opening VS Code...", "step": 2, "total": 5})
        nova_broadcast("STEP_DONE",  {"message": "✓ Code written successfully"})
        nova_broadcast("STEP_ERROR", {"message": "Error found — self-correcting...", "error": "SyntaxError"})
    """
    if data is None:
        data = {}
    _manager.broadcast_sync(event_type, data)


async def nova_broadcast_async(event_type: str, data: Dict[str, Any] = None):
    """Async version of nova_broadcast — use in FastAPI async routes."""
    if data is None:
        data = {}
    await _manager.broadcast_async(event_type, data)


# ══════════════════════════════════════════════════════════════════
# TASK CONTEXT MANAGER — Auto step counter for multi-step tasks
# ══════════════════════════════════════════════════════════════════

class NovaTask:
    """
    Context manager that broadcasts task progress automatically.

    Usage:
        with NovaTask("Building farewell website", total_steps=5) as task:
            task.step("Creating folder...")
            os.makedirs(folder)
            task.done("Folder created!")

            task.step("Writing HTML...")
            # ... write files
            task.done("Files written!")
    """

    def __init__(self, task_name: str, total_steps: int = 0):
        self.task_name = task_name
        self.total_steps = total_steps
        self.current_step = 0

    def __enter__(self):
        nova_broadcast("NOVA_THINKING", {
            "message": f"Planning: {self.task_name}",
            "task": self.task_name,
        })
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is None:
            nova_broadcast("TASK_COMPLETE", {
                "message": f"✅ {self.task_name} — Done!",
                "task": self.task_name,
                "steps_completed": self.current_step,
            })
        else:
            nova_broadcast("TASK_FAILED", {
                "message": f"❌ {self.task_name} — Failed: {exc_val}",
                "task": self.task_name,
                "error": str(exc_val),
            })
        return False  # Don't suppress exceptions

    def step(self, message: str, details: str = ""):
        self.current_step += 1
        nova_broadcast("STEP_START", {
            "message": message,
            "step": self.current_step,
            "total": self.total_steps or "?",
            "details": details,
            "task": self.task_name,
        })

    def done(self, message: str):
        nova_broadcast("STEP_DONE", {
            "message": f"✓ {message}",
            "step": self.current_step,
            "task": self.task_name,
        })

    def error(self, message: str, error: str = ""):
        nova_broadcast("STEP_ERROR", {
            "message": f"⚠ {message}",
            "step": self.current_step,
            "error": error,
            "task": self.task_name,
        })

    def browser(self, message: str, url: str = ""):
        nova_broadcast("BROWSER_ACTION", {
            "message": message,
            "url": url,
            "step": self.current_step,
            "task": self.task_name,
        })

    def vault(self, message: str):
        nova_broadcast("VAULT_ACCESS", {
            "message": message,
            "step": self.current_step,
            "task": self.task_name,
        })


# ══════════════════════════════════════════════════════════════════
# FASTAPI WEBSOCKET ROUTE (register in main.py)
# ══════════════════════════════════════════════════════════════════

async def websocket_nova_status(websocket: WebSocket):
    """
    WebSocket handler for ws://localhost:8000/ws/nova-status

    Register in main.py:
        from modules.realtime_sync import websocket_nova_status, get_connection_manager
        @app.websocket("/ws/nova-status")
        async def ws_nova_status(websocket: WebSocket):
            await websocket_nova_status(websocket)
    """
    manager = get_connection_manager()
    await manager.connect(websocket)

    # Send welcome event
    await manager.broadcast_async("NOVA_ONLINE", {
        "message": "Nova is online and ready! 🌟",
        "connections": manager.connection_count,
    })

    try:
        while True:
            # Keep alive — wait for ping from client or timeout
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
                # Client sent a ping — respond with pong
                if data == "ping":
                    await websocket.send_text(json.dumps({
                        "event": "HEARTBEAT",
                        "data": {"status": "alive", "connections": manager.connection_count},
                        "timestamp": datetime.now().isoformat(),
                    }))
            except asyncio.TimeoutError:
                # 30s elapsed — send server-side heartbeat
                try:
                    await websocket.send_text(json.dumps({
                        "event": "HEARTBEAT",
                        "data": {"status": "alive", "connections": manager.connection_count},
                        "timestamp": datetime.now().isoformat(),
                    }))
                except Exception:
                    break
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        logger.warning(f"[WS] Error: {e}")
        manager.disconnect(websocket)


# ══════════════════════════════════════════════════════════════════
# STARTUP HOOK — Call this in main.py on_startup
# ══════════════════════════════════════════════════════════════════

def init_realtime_sync():
    """
    Initialize the WebSocket manager with the current event loop.
    Call this from FastAPI's @app.on_event("startup") handler.
    """
    loop = asyncio.get_event_loop()
    _manager.set_loop(loop)
    logger.info("[WS] Real-time sync engine initialized ✓")
