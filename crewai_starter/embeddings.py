"""Opt-in dense embeddings via an operator-managed Ollama server."""
import math
import os
import httpx
from .settings import ConfigurationError


class OllamaEmbeddings:
    def __init__(self):
        self.url = os.getenv("STARTER_EMBEDDING_URL", "http://127.0.0.1:11434").rstrip("/")
        self.model = os.getenv("STARTER_EMBEDDING_MODEL", "nomic-embed-text").strip()
        if not self.model or not self.url.startswith(("http://", "https://")):
            raise ConfigurationError("Invalid Ollama embedding configuration.")

    def encode(self, texts: list[str]) -> list[list[float]]:
        try:
            vectors = []
            with httpx.Client(timeout=60, trust_env=False, follow_redirects=False) as client:
                for start in range(0, len(texts), 16):
                    batch = texts[start:start + 16]
                    response = client.post(self.url + "/api/embed", json={
                        "model": self.model, "input": batch, "truncate": False,
                    })
                    response.raise_for_status()
                    matrix = response.json()["embeddings"]
                    if not isinstance(matrix, list) or len(matrix) != len(batch):
                        raise ValueError("Invalid embedding count")
                    vectors.extend(matrix)
            size = len(vectors[0])
            if not 1 <= size <= 4096 or any(
                len(v) != size or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in v)
                or not any(v) for v in vectors
            ):
                raise ValueError("Invalid embedding vectors")
            return vectors
        except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, OverflowError):
            raise ConfigurationError("Ollama embeddings unavailable or invalid.") from None
