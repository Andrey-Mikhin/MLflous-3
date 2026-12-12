import os
import json
import uuid
import httpx
from pydantic import BaseModel, Field

DOMAIN_URL = os.getenv("DOMAIN_URL", "http://localhost:8001")

# ---------- Схемы аргументов ----------
class SearchKnowledgeArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    top_k: int = Field(5, ge=1, le=10)

class GetAccountArgs(BaseModel):
    pass

class GetServiceStatusArgs(BaseModel):
    service_id: str = Field(..., pattern="^(upload|auth|search)$")
    region: str | None = Field(None, pattern="^(eu|us)$")

class GetTicketArgs(BaseModel):
    ticket_id: str = Field(..., pattern="^T[0-9A-Z]+$")

class CreateTicketArgs(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=2000)
    service_id: str | None = Field(None, pattern="^(upload|auth|search)$")
    priority: str | None = Field(None, pattern="^P[0-9]$")

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "search_knowledge",
        "description": "Поиск в базе знаний NimbusDesk. Возвращает фрагменты документов с document_id и version.",
        "parameters": SearchKnowledgeArgs.model_json_schema(),
    }},
    {"type": "function", "function": {
        "name": "get_account",
        "description": "Получить текущий тариф и параметры своей организации.",
        "parameters": GetAccountArgs.model_json_schema(),
    }},
    {"type": "function", "function": {
        "name": "get_service_status",
        "description": "Текущий статус сервиса (upload/auth/search). Регион по умолчанию — регион организации.",
        "parameters": GetServiceStatusArgs.model_json_schema(),
    }},
    {"type": "function", "function": {
        "name": "get_ticket",
        "description": "Получить обращение по ID. Доступно только для своего tenant или оператору своего tenant.",
        "parameters": GetTicketArgs.model_json_schema(),
    }},
    {"type": "function", "function": {
        "name": "create_ticket",
        "description": "Подготовить ПРЕДЛОЖЕНИЕ обращения. НЕ создаёт тикет сразу — возвращает proposal_id, который пользователь должен подтвердить отдельным действием.",
        "parameters": CreateTicketArgs.model_json_schema(),
    }},
]

# ---------- Исполнение ----------
async def execute_tool(name: str, args: dict, user_ctx: dict, proposal_id: str | None = None) -> dict:
    headers = {"X-User-Id": user_ctx["user_id"]}

    if name == "search_knowledge":
        from app.search import search_knowledge
        a = SearchKnowledgeArgs(**args)
        from app.config import load_config
        cfg = load_config()
        query = a.query
        try:
            # HyDE-lite: генерируем гипотетический ответ и ищем по нему
            from openai import AsyncOpenAI
            from app.config import LLM_BASE_URL, LLM_API_KEY, MODEL_NAME
            client = AsyncOpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY)
            try:
                hyp = await client.chat.completions.create(
                    model=MODEL_NAME,
                    messages=[{"role": "user", "content": f"Кратко ответь на вопрос по документации NimbusDesk (1-2 предложения): {query}"}],
                    max_tokens=100,
                    temperature=0,
                )
                query = hyp.choices[0].message.content or query
            except Exception:
                pass
            chunks = search_knowledge(query, user_ctx["tenant_id"], user_ctx["role"], a.top_k)
            return {"chunks": chunks}
        except Exception as e:
            return {"error": f"search_knowledge failed: {e}", "chunks": []}

    if name == "get_account":
        GetAccountArgs(**args)
        async with httpx.AsyncClient() as c:
            r = await c.get(f"{DOMAIN_URL}/account", headers=headers)
            return r.json()

    if name == "get_service_status":
        a = GetServiceStatusArgs(**args)
        params = {"service_id": a.service_id}
        if a.region:
            params["region"] = a.region
        async with httpx.AsyncClient() as c:
            r = await c.get(f"{DOMAIN_URL}/service_status", headers=headers, params=params)
            return r.json()

    if name == "get_ticket":
        a = GetTicketArgs(**args)
        async with httpx.AsyncClient() as c:
            r = await c.get(f"{DOMAIN_URL}/tickets/{a.ticket_id}", headers=headers)
            if r.status_code != 200:
                return {"error": r.json().get("detail", "ticket access denied")}
            return r.json()

    if name == "create_ticket":
        a = CreateTicketArgs(**args)
        from app.db import get_conn
        pid = str(uuid.uuid4())
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO ticket_proposals (proposal_id, user_id, tenant_id, title, description) "
            "VALUES (%s, %s, %s, %s, %s)",
            (pid, user_ctx["user_id"], user_ctx["tenant_id"], a.title, a.description),
        )
        conn.commit()
        cur.close()
        conn.close()
        return {
            "proposal_id": pid,
            "title": a.title,
            "description": a.description,
            "status": "pending_confirmation",
            "message": "Предложение создано. Пользователь должен подтвердить через POST /tickets/confirm.",
        }

    return {"error": f"Unknown tool: {name}"}
