"""Bounded local lexical or dense-vector retrieval with Qdrant and DuckDB metadata."""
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
    """Reuse a content-addressed local index; rebuild on corpus or encoder changes."""
    from contextlib import nullcontext
    import duckdb
    from filelock import FileLock, Timeout
    from qdrant_client import QdrantClient, models
    from .storage import state_directory
    from .embeddings import OllamaEmbeddings

    load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)
    directory = directory if directory is not None else Path(os.getenv("STARTER_KNOWLEDGE_DIR", "knowledge"))
    if not 1 <= limit <= 5:
        raise ValueError("Knowledge hit limit must be 1–5.")
    mode = os.getenv("STARTER_RETRIEVAL_MODE", "lexical")
    if mode not in {"lexical", "semantic"}:
        raise ConfigurationError("Retrieval mode must be lexical or semantic.")
    encoder = OllamaEmbeddings() if mode == "semantic" else None
    query = encoder.encode([topic])[0] if encoder else lexical_vector(topic)
    if not encoder and not query.indices:
        return []
    rows = [(point_id, citation.document, citation.chunk_id, excerpt)
            for point_id, citation, excerpt in _chunks(directory)]
    if not rows:
        raise ConfigurationError("No readable knowledge chunks were found.")
    fingerprint = sha256(repr(("v2", mode, encoder.model if encoder else None,
                               encoder.url if encoder else None, len(query) if encoder else None,
                               rows)).encode()).hexdigest()
    state = state_directory()
    lock = FileLock(str(state / "knowledge.lock"), timeout=30) if state else nullcontext()
    try:
        with lock:
            db = duckdb.connect(str(state / "knowledge.duckdb") if state else ":memory:")
            try:
                client = QdrantClient(path=str(state / "qdrant")) if state else QdrantClient(":memory:")
                try:
                    db.execute("CREATE TABLE IF NOT EXISTS chunks (point_id INTEGER PRIMARY KEY, document VARCHAR, chunk_id VARCHAR, excerpt VARCHAR)")
                    db.execute("CREATE TABLE IF NOT EXISTS index_version (fingerprint VARCHAR)")
                    version = db.execute("SELECT fingerprint FROM index_version").fetchone()
                    valid = (version == (fingerprint,) and client.collection_exists("knowledge")
                             and client.count("knowledge", exact=True).count == len(rows))
                    if not valid:
                        # Invalidate first so an interrupted rebuild cannot be mistaken for a valid index.
                        db.execute("DELETE FROM index_version")
                        if client.collection_exists("knowledge"):
                            client.delete_collection("knowledge")
                        if encoder:
                            vectors = encoder.encode([row[3] for row in rows])
                            if any(len(v) != len(query) for v in vectors):
                                raise ConfigurationError("Embedding dimensions changed; check model configuration.")
                            client.create_collection("knowledge", vectors_config={"semantic": models.VectorParams(size=len(query), distance=models.Distance.COSINE)})
                        else:
                            vectors = [lexical_vector(row[3]) for row in rows]
                            client.create_collection("knowledge", vectors_config={}, sparse_vectors_config={"lexical": models.SparseVectorParams()})
                        client.upsert("knowledge", [models.PointStruct(id=row[0], vector={mode: vector})
                                                     for row, vector in zip(rows, vectors)], wait=True)
                        db.execute("BEGIN TRANSACTION")
                        db.execute("DELETE FROM chunks")
                        db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?)", rows)
                        db.execute("INSERT INTO index_version VALUES (?)", [fingerprint])
                        db.execute("COMMIT")
                    hits = client.query_points("knowledge", query=query, using=mode,
                                               limit=min(len(rows), limit * 3)).points
                    result = []
                    query_tokens = set(tokens(topic))
                    for hit in hits:
                        document, chunk_id, excerpt = db.execute(
                            "SELECT document, chunk_id, excerpt FROM chunks WHERE point_id = ?", [hit.id]
                        ).fetchone()
                        if hit.score <= 0 or (not encoder and not query_tokens.intersection(tokens(excerpt))):
                            continue
                        result.append(KnowledgeHit(document=document, chunk_id=chunk_id, excerpt=excerpt,
                                                   score=round(float(hit.score), 6)))
                        if len(result) == limit:
                            break
                    return result
                finally:
                    client.close()
            finally:
                db.close()
    except Timeout:
        raise ConfigurationError("Knowledge index is busy; retry later.") from None
