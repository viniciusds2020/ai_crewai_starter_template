"""Optional semantic segmentation, parent-child evidence expansion and reranking."""
from dataclasses import dataclass
from functools import lru_cache
import math
import os
import re

import httpx
from .chunking import Chunk, SOCIAL
from .embeddings import OllamaEmbeddings
from .settings import ConfigurationError

MAX_UNITS = 8192
MAX_SEMANTIC_SEGMENTS = 8192
CHILD_SIZE = 480


@dataclass(frozen=True)
class RetrievalUnit:
    search: Chunk
    evidence: Chunk


def _bool(name):
    value = os.getenv(name, "false").strip().lower()
    if value not in {"true", "false"}:
        raise ConfigurationError(f"{name} must be true or false.")
    return value == "true"


@dataclass(frozen=True)
class RetrievalOptions:
    chunking: str = "fixed"
    parent_child: bool = False
    rerank: str = "none"
    threshold: float = .55

    @classmethod
    def from_env(cls):
        chunking = os.getenv("STARTER_CHUNKING_MODE", "fixed")
        rerank = os.getenv("STARTER_RERANK_MODE", "none")
        if chunking not in {"fixed", "semantic"} or rerank not in {"none", "lexical", "tei"}:
            raise ConfigurationError("Unknown chunking or reranking mode.")
        try:
            threshold = float(os.getenv("STARTER_SEMANTIC_THRESHOLD", "0.55"))
        except ValueError:
            raise ConfigurationError("Invalid semantic threshold.") from None
        if not math.isfinite(threshold) or not -1 <= threshold <= 1:
            raise ConfigurationError("Semantic threshold must be between -1 and 1.")
        return cls(chunking, _bool("STARTER_PARENT_CHILD"), rerank, threshold)


def _fixed_ranges(text):
    """Disjoint contiguous ranges of small passages with whitespace preference."""
    start = 0
    while start < len(text):
        end = min(len(text), start + CHILD_SIZE)
        if end < len(text):
            cut = max(text.rfind("\n", start+CHILD_SIZE//2, end), text.rfind(" ", start+CHILD_SIZE//2, end))
            if cut > start:
                end = cut + 1
        yield start, end
        start = end


def _sentences(text):
    """Sentence-ish source ranges; long sentences are bounded without rewriting."""
    start = 0
    for boundary in list(re.finditer(r"(?<=[.!?])\s+|\n+", text)) + [None]:
        end = boundary.end() if boundary else len(text)
        for a, b in _fixed_ranges(text[start:end]):
            if text[start+a:start+b].strip():
                yield start+a, start+b
        start = end


def _cos(a, b):
    if len(a) != len(b):
        raise ConfigurationError("Semantic chunk embeddings have inconsistent dimensions.")
    na, nb = math.sqrt(sum(v*v for v in a)), math.sqrt(sum(v*v for v in b))
    if not na or not nb:
        raise ConfigurationError("Semantic chunk embedding has zero norm.")
    return sum(x*y for x, y in zip(a, b)) / (na*nb)


def _atomic(chunk):
    return chunk.profile in SOCIAL | {"structured"} or (chunk.media is not None and chunk.media.kind == "table")


@lru_cache(maxsize=1)
def _semantic_ranges(chunks, url, model, threshold):
    """Cache one corpus segmentation in-process; cache key includes content and endpoint."""
    encoder = OllamaEmbeddings()
    segment_lists = [list(_sentences(c.excerpt)) if not _atomic(c) else [] for c in chunks]
    texts = [c.excerpt[a:b] for c, ranges in zip(chunks, segment_lists) if len(ranges) > 1 for a,b in ranges]
    if len(texts) > MAX_SEMANTIC_SEGMENTS:
        raise ConfigurationError("Semantic segmentation exceeds its passage limit.")
    vectors = iter(encoder.encode(texts) if texts else [])
    results = []
    for chunk, ranges in zip(chunks, segment_lists):
        if len(ranges) <= 1:
            results.append([(0, len(chunk.excerpt))])
            continue
        local = [next(vectors) for _ in ranges]
        spans = []
        start, end = ranges[0]
        for i, (a,b) in enumerate(ranges[1:], 1):
            if b-start > CHILD_SIZE or _cos(local[i-1], local[i]) < threshold:
                spans.append((start, end))
                start = a
            end = b
        spans.append((start,end))
        results.append(spans)
    return results


def build_units(chunks, options):
    if options.chunking == "fixed" and not options.parent_child:
        return [RetrievalUnit(c,c) for c in chunks]
    ranges_by_chunk = None
    if options.chunking == "semantic":
        encoder = OllamaEmbeddings()
        ranges_by_chunk = _semantic_ranges(tuple(chunks), encoder.url, encoder.model, options.threshold)
    units = []
    for i, parent in enumerate(chunks):
        if _atomic(parent):
            units.append(RetrievalUnit(parent,parent))
            continue
        ranges = ranges_by_chunk[i] if ranges_by_chunk is not None else list(_fixed_ranges(parent.excerpt))
        for start,end in ranges:
            excerpt = parent.excerpt[start:end].strip()
            if not excerpt:
                continue
            child = parent if start == 0 and end == len(parent.excerpt) else Chunk(
                parent.document, parent.profile, parent.section,
                f"{parent.locator} child chars {start}:{end}", excerpt, parent.source, parent.media)
            units.append(RetrievalUnit(child, parent if options.parent_child else child))
            if len(units) > MAX_UNITS:
                raise ConfigurationError("Retrieval units exceed their limit.")
    return units


def tei_scores(query, texts):
    """Validated, bounded call to an operator-managed TEI /rerank service."""
    url = os.getenv("STARTER_RERANK_URL", "http://127.0.0.1:8080").rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ConfigurationError("Invalid reranker endpoint.")
    try:
        with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
            response = client.post(url + "/rerank", json={"query": query, "texts": texts, "return_text": False})
            response.raise_for_status()
            rows = response.json()
        if not isinstance(rows,list) or len(rows) != len(texts):
            raise ValueError("Invalid rerank count.")
        scores = {}
        for row in rows:
            i, score = row["index"], row["score"]
            if type(i) is not int or i not in range(len(texts)) or i in scores or type(score) not in {int,float} or not math.isfinite(score):
                raise ValueError("Invalid rerank result.")
            scores[i] = float(score)
        return scores
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError):
        raise ConfigurationError("TEI reranker unavailable or invalid.") from None
