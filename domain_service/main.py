import os
import uuid
from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel
import psycopg2
import psycopg2.extras

app = FastAPI(title="NimbusDesk Domain Service")

def get_conn():
    return psycopg2.connect(
        os.getenv("POSTGRES_URL", "postgresql://nimbus:nimbus@localhost:5432/nimbus")
    )

def get_identity(user_id: str):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT user_id, tenant_id, role FROM identities WHERE user_id = %s", (user_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        raise HTTPException(404, f"Unknown user: {user_id}")
    return dict(row)

# ---------- GET /account ----------
@app.get("/account")
def get_account(x_user_id: str = Header(...)):
    ident = get_identity(x_user_id)
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM accounts WHERE tenant_id = %s", (ident["tenant_id"],))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        raise HTTPException(404, "Account not found")
    return dict(row)

# ---------- GET /service_status ----------
@app.get("/service_status")
def get_service_status(
    service_id: str = Query(...),
    region: str | None = Query(None),
    x_user_id: str = Header(...),
):
    if service_id not in {"upload", "auth", "search"}:
        raise HTTPException(400, f"Unknown service_id: {service_id}")
    ident = get_identity(x_user_id)
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    if region:
        cur.execute(
            "SELECT * FROM service_statuses WHERE service_id = %s AND region = %s",
            (service_id, region),
        )
    else:
        cur.execute(
            "SELECT * FROM service_statuses WHERE service_id = %s AND region = "
            "(SELECT region FROM accounts WHERE tenant_id = %s)",
            (service_id, ident["tenant_id"]),
        )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        raise HTTPException(404, "Service status not found")
    return dict(row)

# ---------- GET /tickets/{ticket_id} ----------
@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: str, x_user_id: str = Header(...)):
    ident = get_identity(x_user_id)
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM tickets WHERE ticket_id = %s", (ticket_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        raise HTTPException(404, "Ticket not found")
    t = dict(row)
    # права: свой tenant, либо оператор своего tenant
    if t["tenant_id"] != ident["tenant_id"]:
        raise HTTPException(403, "Access denied: different tenant")
    if ident["role"] != "operator" and t["user_id"] != ident["user_id"]:
        raise HTTPException(403, "Access denied: not your ticket")
    return t

# ---------- POST /tickets ----------
class TicketCreate(BaseModel):
    title: str
    description: str
    service_id: str | None = None
    priority: str | None = None

@app.post("/tickets")
def create_ticket(
    body: TicketCreate,
    x_user_id: str = Header(...),
    idempotency_key: str = Header(...),
):
    ident = get_identity(x_user_id)
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    # идемпотентность: если ключ уже использован — вернуть существующий
    cur.execute(
        "SELECT * FROM tickets WHERE tenant_id = %s AND idempotency_key = %s",
        (ident["tenant_id"], idempotency_key),
    )
    existing = cur.fetchone()
    if existing:
        cur.close()
        conn.close()
        return dict(existing)

    ticket_id = "T" + uuid.uuid4().hex[:8].upper()
    cur.execute(
        "INSERT INTO tickets (ticket_id, tenant_id, user_id, service_id, title, description, priority, status, idempotency_key) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, 'open', %s) RETURNING *",
        (ticket_id, ident["tenant_id"], ident["user_id"], body.service_id,
         body.title, body.description, body.priority, idempotency_key),
    )
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return dict(row)

# ---------- POST /internal/reset (для eval) ----------
@app.post("/internal/reset")
def reset(x_test_run_id: str = Header(...)):
    """Сброс состояния для eval-сценария: удаляем тикеты, созданные этим run_id."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM tickets WHERE idempotency_key LIKE %s", (f"{x_test_run_id}:%",))
    conn.commit()
    cur.close()
    conn.close()
    return {"reset": True}

@app.get("/health")
def health():
    return {"status": "ok"}
