"""
WebSocket Router
Real-time backtest progress via Redis pub/sub → WebSocket.
"""
import json
import asyncio
import structlog
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.config import settings

router = APIRouter()
log = structlog.get_logger()


@router.websocket("/backtest/{backtest_id}")
async def backtest_progress_ws(websocket: WebSocket, backtest_id: str):
    """
    WebSocket endpoint for real-time backtest progress.
    Subscribes to Redis channel and forwards messages to client.
    """
    await websocket.accept()
    log.info("ws_connected", backtest_id=backtest_id)

    try:
        import redis.asyncio as aioredis

        r = await aioredis.from_url(settings.REDIS_URL)
        pubsub = r.pubsub()
        await pubsub.subscribe(f"backtest:{backtest_id}")

        await websocket.send_json({
            "step": "connected",
            "progress": 0,
            "message": "Connected to backtest stream",
        })

        # Listen for messages with timeout
        timeout_seconds = 900  # 15 minutes max
        elapsed = 0
        interval = 0.1

        while elapsed < timeout_seconds:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)

            if message and message["type"] == "message":
                data = json.loads(message["data"])
                await websocket.send_json(data)

                # Disconnect when complete
                if data.get("progress", 0) >= 100 or data.get("step") in ("complete", "error"):
                    await asyncio.sleep(0.5)
                    break

            await asyncio.sleep(interval)
            elapsed += interval

        await pubsub.unsubscribe(f"backtest:{backtest_id}")
        await r.aclose()

    except WebSocketDisconnect:
        log.info("ws_disconnected", backtest_id=backtest_id)
    except Exception as e:
        log.error("ws_error", backtest_id=backtest_id, error=str(e))
        try:
            await websocket.send_json({
                "step": "error",
                "message": str(e),
                "progress": -1,
            })
        except Exception:
            pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
