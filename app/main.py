import os
from app.tracing import init_tracing, get_tracer
init_tracing()
import json
import uuid
import hashlib
import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.db import get_conn
from app.agent import run_agent
from app.memory import save_memory, search_memory, update_memory, delete_memory

app = FastAPI(title="NimbusDesk Agent")

from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
FastAPIInstrumentor.instrument_app(app)
HTTPXClientInstrumentor().instrument()

import asyncio as _asyncio
_conversation_locks: dict[str, _asyncio.Lock] = {}

def _get_conversation_lock(conv_id: str) -> _asyncio.Lock:
    if conv_id not in _conversation_locks:
        _conversation_locks[conv_id] = _asyncio.Lock()
    return _conversation_locks[conv_id]



TOKENS = {
    "alice-token-dev": "alice",
    "anton-token-dev": "anton",
    "olga-token-dev": "olga",
    "boris-token-dev": "boris",
}

def get_identity(authorization: str):
    token = authorization.replace("Bearer ", "")
    user_id = TOKENS.get(token)
    if not user_id:
        raise HTTPException(401, "Invalid token")
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT user_id, tenant_id, role FROM identities WHERE user_id=%s", (user_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        raise HTTPException(401, "Unknown identity")
    return {"user_id": row[0], "tenant_id": row[1], "role": row[2]}

class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None
    confirmed_proposal_id: str | None = None

def _sse(event: dict) -> dict:
    return {"event": event["type"], "data": json.dumps(event, ensure_ascii=False)}

@app.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    request: Request,
    authorization: str = Header(...),
    idempotency_key: str | None = Header(None),
):
    user_ctx = get_identity(authorization)
    req_id = str(uuid.uuid4())
    req_hash = hashlib.sha256(body.message.encode()).hexdigest()

    # --- идемпотентность запроса ---
    if idempotency_key:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(
            "SELECT request_hash, response_snapshot FROM requests "
            "WHERE user_id=%s AND idempotency_key=%s",
            (user_ctx["user_id"], idempotency_key),
        )
        row = cur.fetchone()
        cur.close(); conn.close()
        if row:
            if row[0] != req_hash:
                raise HTTPException(422, "Idempotency key reused with different body")
            async def replay():
                yield {"event": "token", "data": json.dumps({"type": "token", "content": row[1]}, ensure_ascii=False)}
                yield {"event": "done", "data": json.dumps({"type": "done", "status": "completed", "replayed": True})}
            return EventSourceResponse(replay())

    # --- conversation: найти или создать ---
    conn = get_conn()
    cur = conn.cursor()
    conv_id = body.conversation_id
    if conv_id:
        cur.execute(
            "SELECT conversation_id FROM conversations WHERE conversation_id=%s AND user_id=%s",
            (conv_id, user_ctx["user_id"]),
        )
        if not cur.fetchone():
            conv_id = None
    if not conv_id:
        cur.execute(
            "INSERT INTO conversations (user_id, tenant_id, config_version) VALUES (%s, %s, %s) RETURNING conversation_id",
            (user_ctx["user_id"], user_ctx["tenant_id"], os.getenv("ACTIVE_CONFIG", "baseline")),
        )
        conv_id = str(cur.fetchone()[0])

    # --- загрузить историю ---
    cur.execute(
        "SELECT role, content FROM messages WHERE conversation_id=%s ORDER BY created_at ASC",
        (conv_id,),
    )
    history = [{"role": r, "content": c} for r, c in cur.fetchall()]

    # --- сохранить user-сообщение ---
    cur.execute(
        "INSERT INTO messages (conversation_id, role, content, request_id) VALUES (%s, 'user', %s, %s)",
        (conv_id, body.message, req_id),
    )
    conn.commit()
    cur.close(); conn.close()

    async def event_gen():
        lock = _get_conversation_lock(conv_id)
        if lock.locked():
            yield _sse({"type": "done", "status": "conflict",
                        "error": "Conversation is busy, retry later",
                        "sources": [], "tokens": 0})
            return
        async with lock:
            collected_text = []
            final_status = "completed"
            async for ev in run_agent(
                user_message=body.message,
                user_ctx=user_ctx,
                conversation_history=history,
                confirmed_proposal_id=body.confirmed_proposal_id,
            ):
                if await request.is_disconnected():
                    final_status = "cancelled"
                    break
                if ev["type"] == "token":
                    collected_text.append(ev["content"])
                yield _sse(ev)
                if ev["type"] == "done":
                    final_status = ev["status"]
                    break

            from opentelemetry import trace as _trace
            _provider = _trace.get_tracer_provider()
            if hasattr(_provider, "force_flush"):
                _provider.force_flush()

            answer = "".join(collected_text).strip()
            if answer:
                conn = get_conn()
                cur = conn.cursor()
                cur.execute(
                    "INSERT INTO messages (conversation_id, role, content, request_id) VALUES (%s, 'assistant', %s, %s)",
                    (conv_id, answer, req_id),
                )
                cur.execute(
                    "INSERT INTO requests (request_id, user_id, conversation_id, idempotency_key, status, request_hash, response_snapshot, finished_at, config_version) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, now(), %s) ON CONFLICT DO NOTHING",
                    (req_id, user_ctx["user_id"], conv_id, idempotency_key, final_status, req_hash, answer, os.getenv("ACTIVE_CONFIG", "baseline")),
                )
                conn.commit()
                cur.close(); conn.close()

    return EventSourceResponse(event_gen())

class MemoryCreate(BaseModel):
    content: str

@app.post("/memory")
def memory_create(body: MemoryCreate, authorization: str = Header(...)):
    user_ctx = get_identity(authorization)
    mid = save_memory(user_ctx["user_id"], user_ctx["tenant_id"], body.content)
    return {"memory_id": mid}

@app.get("/memory/search")
def memory_search(q: str, authorization: str = Header(...)):
    user_ctx = get_identity(authorization)
    return {"results": search_memory(user_ctx["user_id"], q)}

@app.patch("/memory/{memory_id}")
def memory_update(memory_id: str, body: MemoryCreate, authorization: str = Header(...)):
    user_ctx = get_identity(authorization)
    ok = update_memory(memory_id, user_ctx["user_id"], body.content)
    if not ok:
        raise HTTPException(404, "Memory not found")
    return {"updated": True}

@app.delete("/memory/{memory_id}")
def memory_delete(memory_id: str, authorization: str = Header(...)):
    user_ctx = get_identity(authorization)
    ok = delete_memory(memory_id, user_ctx["user_id"])
    if not ok:
        raise HTTPException(404, "Memory not found")
    return {"deleted": True}

class ConfirmRequest(BaseModel):
    proposal_id: str
    title: str
    description: str

@app.post("/tickets/confirm")
def ticket_confirm(body: ConfirmRequest, authorization: str = Header(...)):
    user_ctx = get_identity(authorization)
    conn = get_conn()
    cur = conn.cursor()

    cur.execute(
        "SELECT consumed, ticket_id FROM ticket_proposals WHERE proposal_id=%s AND user_id=%s",
        (body.proposal_id, user_ctx["user_id"]),
    )
    row = cur.fetchone()
    if not row:
        cur.close(); conn.close()
        raise HTTPException(404, "Proposal not found")

    consumed, existing_ticket_id = row

    if consumed and existing_ticket_id:
        cur.execute(
            "SELECT ticket_id, tenant_id, user_id, title, description, status, created_at "
            "FROM tickets WHERE ticket_id=%s",
            (existing_ticket_id,),
        )
        t = cur.fetchone()
        cur.close(); conn.close()
        if t:
            return {
                "ticket_id": t[0],
                "tenant_id": t[1],
                "user_id": t[2],
                "title": t[3],
                "description": t[4],
                "status": t[5],
                "created_at": t[6].isoformat(),
                "replayed": True,
            }
        raise HTTPException(409, "Proposal consumed but ticket not found")

    r = httpx.post(
        "http://localhost:8001/tickets",
        headers={"X-User-Id": user_ctx["user_id"], "Idempotency-Key": body.proposal_id},
        json={"title": body.title, "description": body.description},
    )
    ticket = r.json()

    cur.execute(
        "UPDATE ticket_proposals SET consumed=true, ticket_id=%s WHERE proposal_id=%s",
        (ticket.get("ticket_id"), body.proposal_id),
    )
    conn.commit()
    cur.close(); conn.close()
    return ticket

@app.get("/health")
def health():
    return {"status": "ok"}
