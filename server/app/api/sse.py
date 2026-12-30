import asyncio
import json
import time

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from app.core.container import container

router = APIRouter(tags=["events"])


@router.get("/api/events")
async def events(request: Request, since_id: int = Query(0, ge=0)) -> StreamingResponse:
    header_last = request.headers.get("last-event-id")
    if header_last and header_last.isdigit():
        since_id = max(since_id, int(header_last))

    async def gen():
        cursor = since_id
        last_beat = 0.0
        while True:
            if await request.is_disconnected():
                break
            rows = container.db.query(
                "SELECT id, topic, entity_id, type, data_json, created_at "
                "FROM events WHERE id > ? ORDER BY id LIMIT 100",
                (cursor,),
            )
            if rows:
                for r in rows:
                    payload = {
                        "id": r["id"],
                        "topic": r["topic"],
                        "entity_id": r["entity_id"],
                        "type": r["type"],
                        "data": json.loads(r["data_json"] or "null"),
                        "ts": r["created_at"],
                    }
                    yield (
                        f"id: {r['id']}\n"
                        "event: message\n"
                        f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                    )
                    cursor = r["id"]
            else:
                now = asyncio.get_event_loop().time()
                if now - last_beat > 10:
                    yield f"event: heartbeat\ndata: {json.dumps({'ts': time.time()})}\n\n"
                    last_beat = now
                await asyncio.sleep(0.5)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
