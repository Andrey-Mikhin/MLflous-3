import json
from pgvector.psycopg2 import register_vector
from app.db import get_conn
from app.rag import embed

def _conn():
    conn = get_conn()
    register_vector(conn)
    return conn

def save_memory(user_id: str, tenant_id: str, content: str) -> str:
    emb = embed([content])[0]
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO user_memory (user_id, tenant_id, content, embedding, version) "
        "VALUES (%s, %s, %s, %s::vector, 1) RETURNING memory_id",
        (user_id, tenant_id, content, emb),
    )
    mid = str(cur.fetchone()[0])
    conn.commit()
    cur.close()
    conn.close()
    return mid

def update_memory(memory_id: str, user_id: str, content: str) -> bool:
    emb = embed([content])[0]
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        "UPDATE user_memory SET content=%s, embedding=%s::vector, version=version+1, updated_at=now() "
        "WHERE memory_id=%s AND user_id=%s AND deleted=false",
        (content, emb, memory_id, user_id),
    )
    ok = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return ok

def delete_memory(memory_id: str, user_id: str) -> bool:
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        "UPDATE user_memory SET deleted=true, updated_at=now() "
        "WHERE memory_id=%s AND user_id=%s",
        (memory_id, user_id),
    )
    ok = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return ok

def search_memory(user_id: str, query: str, top_k: int = 3) -> list[dict]:
    """Векторный поиск + reconciliation по version/deleted."""
    emb = embed([query])[0]
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT memory_id, content, version, deleted FROM user_memory "
        "WHERE user_id=%s AND deleted=false "
        "ORDER BY embedding <=> %s::vector LIMIT %s",
        (user_id, emb, top_k * 2),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    out = []
    for mid, content, version, deleted in rows:
        if deleted:
            continue
        out.append({"memory_id": str(mid), "content": content, "version": version})
        if len(out) >= top_k:
            break
    return out
