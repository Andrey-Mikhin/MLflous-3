"""Восстановление векторного индекса памяти из PostgreSQL (источник истины)."""
from pgvector.psycopg2 import register_vector
from app.db import get_conn
from app.rag import embed

def rebuild():
    conn = get_conn()
    register_vector(conn)
    cur = conn.cursor()
    cur.execute("SELECT memory_id, content FROM user_memory WHERE deleted=false")
    rows = cur.fetchall()
    if not rows:
        print("No active memory to rebuild")
        cur.close(); conn.close()
        return
    for mid, content in rows:
        emb = embed([content])[0]
        cur.execute(
            "UPDATE user_memory SET embedding=%s::vector, updated_at=now() WHERE memory_id=%s",
            (emb, mid),
        )
    conn.commit()
    cur.close()
    conn.close()
    print(f"Rebuilt {len(rows)} memory records")

if __name__ == "__main__":
    rebuild()
