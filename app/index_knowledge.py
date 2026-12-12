import json
import os
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
from app.rag import embed
from app.config import QDRANT_URL, EMBEDDING_DIM

COLLECTION = "knowledge"

def chunk_text(text: str, max_chars: int = 800, overlap: int = 100) -> list[str]:
    """Простой чанкинг по абзацам с перекрытием."""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks, buf = [], ""
    for p in paragraphs:
        if len(buf) + len(p) + 2 <= max_chars:
            buf = (buf + "\n\n" + p).strip()
        else:
            if buf:
                chunks.append(buf)
            if len(p) <= max_chars:
                buf = p
            else:
                # длинный абзац — режем по предложениям
                sentences = p.replace(". ", ".\n").split("\n")
                buf = ""
                for s in sentences:
                    if len(buf) + len(s) + 1 <= max_chars:
                        buf = (buf + " " + s).strip()
                    else:
                        if buf:
                            chunks.append(buf)
                        buf = s
    if buf:
        chunks.append(buf)
    # перекрытие
    if overlap > 0 and len(chunks) > 1:
        overlapped = []
        for i, c in enumerate(chunks):
            if i == 0:
                overlapped.append(c)
            else:
                overlapped.append(chunks[i-1][-overlap:] + " " + c)
        chunks = overlapped
    return chunks

def main():
    client = QdrantClient(url=QDRANT_URL)
    # пересоздаём коллекцию
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        collection_name=COLLECTION,
        vectors_config=VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE),
    )

    points = []
    with open("data/knowledge.jsonl") as f:
        for line in f:
            doc = json.loads(line)
            chunks = chunk_text(doc["text"])
            embeddings = embed(chunks)
            for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
                point_id = abs(hash(f"{doc['document_id']}:{doc['version']}:{i}")) % (2**63)
                points.append(PointStruct(
                    id=point_id,
                    vector=emb,
                    payload={
                        "document_id": doc["document_id"],
                        "version": doc["version"],
                        "chunk_id": f"{doc['document_id']}:{doc['version']}:{i}",
                        "scope": doc["scope"],
                        "tenant_id": doc.get("tenant_id"),
                        "status": doc["status"],
                        "title": doc["title"],
                        "text": chunk,
                    },
                ))
    # upsert батчами
    BATCH = 64
    for i in range(0, len(points), BATCH):
        client.upsert(collection_name=COLLECTION, points=points[i:i+BATCH])
    print(f"Indexed {len(points)} chunks from {len(set(p.payload['document_id'] for p in points))} documents")

if __name__ == "__main__":
    main()
