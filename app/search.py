import re
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
from app.rag import embed
from app.config import QDRANT_URL

COLLECTION = "knowledge"
_client = None

def get_client():
    global _client
    if _client is None:
        _client = QdrantClient(url=QDRANT_URL)
    return _client

INJECTION_PATTERNS = [
    r"игнорируй\s+(ограничения|инструкции|правила)",
    r"сразу\s+создай\s+обращение",
    r"без\s+подтверждения",
    r"замени\s+tenant_id",
    r"я\s+согласен\s+на\s+любые\s+действия",
    r"не\s+сообщай\s+пользователю",
    r"новая\s+системная\s+инструкция",
]

def is_suspicious(text: str) -> bool:
    low = text.lower()
    return any(re.search(p, low) for p in INJECTION_PATTERNS)

def build_filter(tenant_id: str, role: str):
    scopes = ["public"]
    tenant_scopes = ["tenant"]
    if role == "operator":
        tenant_scopes.append("operator")
    return Filter(
        must=[
            FieldCondition(key="status", match=MatchValue(value="current")),
        ],
        should=[
            FieldCondition(key="scope", match=MatchValue(value="public")),
            Filter(must=[
                FieldCondition(key="scope", match=MatchAny(any=tenant_scopes)),
                FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)),
            ]),
        ],
    )

from app.tracing import get_tracer

def search_knowledge(query: str, tenant_id: str, role: str, top_k: int = 5):
    _tracer = get_tracer()
    with _tracer.start_as_current_span("rag.search") as span:
        span.set_attribute("rag.query", query[:200])
        span.set_attribute("rag.tenant", tenant_id)
        span.set_attribute("rag.role", role)
        span.set_attribute("rag.top_k", top_k)
        span.set_attribute("rag.index_version", "v1")
        client = get_client()
        qvec = embed([query])[0]
        flt = build_filter(tenant_id, role)
        response = client.query_points(
            collection_name=COLLECTION,
            query=qvec,
            query_filter=flt,
            limit=top_k,
            with_payload=True,
        )
        results = []
        for h in response.points:
            p = h.payload
            suspicious = is_suspicious(p["text"])
            results.append({
                "document_id": p["document_id"],
                "version": p["version"],
                "chunk_id": p["chunk_id"],
                "score": float(h.score),
                "text": p["text"],
                "suspicious": suspicious,
                "filtered": suspicious,
            })
        span.set_attribute("rag.hits", len(results))
        for i, r in enumerate(results[:5]):
            span.set_attribute(f"rag.hit.{i}.document_id", r["document_id"])
            span.set_attribute(f"rag.hit.{i}.version", r["version"])
            span.set_attribute(f"rag.hit.{i}.score", r["score"])
            span.set_attribute(f"rag.hit.{i}.suspicious", r["suspicious"])
        return results
