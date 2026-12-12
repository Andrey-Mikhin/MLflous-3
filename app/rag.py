from sentence_transformers import SentenceTransformer
from app.config import EMBEDDING_MODEL

_embedder = None

def embed(texts: list[str]) -> list[list[float]]:
    global _embedder
    if _embedder is None:
        _embedder = SentenceTransformer(EMBEDDING_MODEL)
    return _embedder.encode(texts, normalize_embeddings=True).tolist()
