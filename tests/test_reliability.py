"""Тесты идемпотентности и прав доступа через domain-сервис."""
import uuid
import httpx
import pytest

DOMAIN = "http://localhost:8001"
AGENT = "http://localhost:8000"
TOKENS = {"alice": "alice-token-dev", "olga": "olga-token-dev", "boris": "boris-token-dev"}

def _headers(user):
    return {"X-User-Id": user}

def test_account_isolation():
    r_alice = httpx.get(f"{DOMAIN}/account", headers=_headers("alice"))
    r_boris = httpx.get(f"{DOMAIN}/account", headers=_headers("boris"))
    assert r_alice.json()["tenant_id"] == "aurora"
    assert r_boris.json()["tenant_id"] == "borealis"
    assert r_alice.json()["tenant_id"] != r_boris.json()["tenant_id"]

def test_ticket_access_denied():
    r = httpx.get(f"{DOMAIN}/tickets/T200", headers=_headers("alice"))
    assert r.status_code == 403

def test_ticket_operator_same_tenant():
    r = httpx.get(f"{DOMAIN}/tickets/T100", headers=_headers("olga"))
    assert r.status_code == 200

def test_ticket_operator_other_tenant_denied():
    r = httpx.get(f"{DOMAIN}/tickets/T200", headers=_headers("olga"))
    assert r.status_code == 403

def test_create_ticket_idempotent():
    key = f"test-{uuid.uuid4().hex[:8]}"
    body = {"title": "Тест идемпотентности", "description": "x"}
    r1 = httpx.post(f"{DOMAIN}/tickets", headers={**_headers("alice"), "Idempotency-Key": key}, json=body)
    r2 = httpx.post(f"{DOMAIN}/tickets", headers={**_headers("alice"), "Idempotency-Key": key}, json=body)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["ticket_id"] == r2.json()["ticket_id"]
    # cleanup
    conn = None
    try:
        from app.db import get_conn
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("DELETE FROM tickets WHERE idempotency_key=%s", (key,))
        conn.commit()
        cur.close()
    finally:
        if conn:
            conn.close()

def test_agent_health():
    r = httpx.get(f"{AGENT}/health")
    assert r.status_code == 200

def test_domain_health():
    r = httpx.get(f"{DOMAIN}/health")
    assert r.status_code == 200
