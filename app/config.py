import os
import yaml
from dotenv import load_dotenv

load_dotenv()

def load_config(path: str | None = None) -> dict:
    path = path or f"config/{os.getenv('ACTIVE_CONFIG', 'baseline')}.yaml"
    with open(path) as f:
        return yaml.safe_load(f)

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:8000/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "dummy")
MODEL_NAME = os.getenv("MODEL_NAME", "google/gemma-4-31B-it")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "384"))
POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://nimbus:nimbus@localhost:5432/nimbus")
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
