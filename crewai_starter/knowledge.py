"""Bounded local lexical-vector retrieval with Qdrant and DuckDB metadata."""
from collections import Counter
from hashlib import sha256, blake2b
from math import sqrt
import os
from pathlib import Path
import re
import unicodedata

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from .settings import ConfigurationError

MAX_FILES = 32
MAX_BYTES = 64 * 1024
MAX_CHUNKS = 256
CHUNK_SIZE = 800
OVERLAP = 100


class KnowledgeCitation(BaseModel):
    document: str = Field(min_length=1, max_length=255)
    chunk_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class KnowledgeHit(KnowledgeCitation):
    excerpt: str
    score: float


def tokens(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return re.findall(r"\b\w{2,}\b", normalized)


def lexical_vector(text: str):
    from qdrant_client.models import SparseVector

    counts = Counter(
        int.from_bytes(blake2b(token.encode(), digest_size=4).digest(), "big")
        for token in tokens(text)
    )
    norm = sqrt(sum(count * count for count in counts.values()))
    indices = sorted(counts)
    return SparseVector(indices=indices, values=[counts[index] / norm for index in indices] if norm else [])


def _documents(directory: Path):
    if not directory.is_dir():
        raise ConfigurationError("Knowledge directory does not exist.")
    files = []
    try:
        for path in sorted(directory.iterdir()):
            if path.name.startswith(".") or path.suffix.lower() not in {".md", ".txt"}:
                continue
            if path.is_symlink() or not path.is_file():
                continue
            files.append(path)
            if len(files) > MAX_FILES:
                raise ConfigurationError("Knowledge directory exceeds the file limit.")
        for path in files:
            with path.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ConfigurationError("A knowledge document exceeds the size limit.")
            yield path.name, raw.decode("utf-8")
    except (OSError, UnicodeError):
        raise ConfigurationError("Knowledge documents must be readable UTF-8 text.") from None


def _chunks(directory: Path):
    count = 0
    for document, text in _documents(directory):
        for start in range(0, len(text), CHUNK_SIZE - OVERLAP):
            excerpt = text[start:start + CHUNK_SIZE].strip()
            if not tokens(excerpt):
                continue
            count += 1
            if count > MAX_CHUNKS:
                raise ConfigurationError("Knowledge directory exceeds the chunk limit.")
            chunk_id = sha256(f"{document}\0{start}\0{excerpt}".encode()).hexdigest()[:32]
            yield count, KnowledgeCitation(document=document, chunk_id=chunk_id), excerpt
            if start + CHUNK_SIZE >= len(text):
                break


def retrieve_knowledge(topic: str, directory: Path | None = None, limit: int = 4) -> list[KnowledgeHit]:
    """Build an ephemeral index; exact-token sparse similarity, not semantic embeddings."""
    import duckdb
    from qdrant_client import QdrantClient, models

    if directory is None:
        load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)
        directory = Path(os.getenv("STARTER_KNOWLEDGE_DIR", "knowledge"))
    if not 1 <= limit <= 5:
        raise ValueError("Knowledge hit limit must be 1–5.")
    query = lexical_vector(topic)
    if not query.indices:
        return []
    db = duckdb.connect(":memory:")
    client = QdrantClient(":memory:")
    try:
        db.execute("CREATE TABLE chunks (point_id INTEGER PRIMARY KEY, document VARCHAR, chunk_id VARCHAR, excerpt VARCHAR)")
        client.create_collection("knowledge", vectors_config={}, sparse_vectors_config={"lexical": models.SparseVectorParams()})
        points = []
        rows = []
        for point_id, citation, excerpt in _chunks(directory):
            rows.append((point_id, citation.document, citation.chunk_id, excerpt))
            points.append(models.PointStruct(id=point_id, vector={"lexical": lexical_vector(excerpt)}))
        if not points:
            raise ConfigurationError("No readable knowledge chunks were found.")
        db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?)", rows)
        client.upsert("knowledge", points, wait=True)
        hits = client.query_points("knowledge", query=query, using="lexical", limit=min(len(points), limit * 3)).points
        result = []
        query_tokens = set(tokens(topic))
        for hit in hits:
            document, chunk_id, excerpt = db.execute(
                "SELECT document, chunk_id, excerpt FROM chunks WHERE point_id = ?", [hit.id]
            ).fetchone()
            if hit.score <= 0 or not query_tokens.intersection(tokens(excerpt)):
                continue
            result.append(KnowledgeHit(document=document, chunk_id=chunk_id, excerpt=excerpt,
                                       score=round(float(hit.score), 6)))
            if len(result) == limit:
                break
        return result
    finally:
        client.close()
        db.close()
