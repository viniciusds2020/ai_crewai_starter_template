"""Bounded local lexical or dense-vector retrieval with Qdrant and DuckDB metadata."""
from collections import Counter
from hashlib import sha256, blake2b
from math import sqrt, log
import os
from pathlib import Path
import re
import unicodedata

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from .settings import ConfigurationError
from .governance.policy import assert_action
from .enterprise.contracts import SourceRef
from .multimodal.contracts import MediaRef
from .chunking import Profile, Strategy, PROFILES, Chunk, build_chunks, MAX_BYTES, MAX_FILES, MAX_CHUNKS
from .advanced_retrieval import RetrievalOptions, build_units, tei_scores
from .routing import ProfileSelector, resolve_route
from .observability import observe

class KnowledgeCitation(BaseModel):
    document: str = Field(min_length=1, max_length=255)
    chunk_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    profile: Profile = "generic"
    section: str = ""
    locator: str = ""
    source: SourceRef | None = None
    media: MediaRef | None = None


class KnowledgeHit(KnowledgeCitation):
    excerpt: str
    score: float
    matched_chunk_id: str | None = None
    matched_excerpt: str | None = None
    matched_locator: str | None = None
    rerank_score: float | None = None
    graph_hops: int | None = None
    graph_reason: str | None = None


def verified_citations(citations, hits):
    """Replace model-supplied provenance with the actual retrieved metadata."""
    by_id = {(hit.document, hit.chunk_id): hit for hit in hits}
    return [KnowledgeCitation.model_validate(by_id[(ref.document, ref.chunk_id)].model_dump(
        include={"document", "chunk_id", "profile", "section", "locator", "source", "media"})) for ref in citations]


def tokens(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return re.findall(r"\b\w+\b", normalized)


def lexical_vector(text: str):
    from qdrant_client.models import SparseVector

    counts = Counter(
        int.from_bytes(blake2b(token.encode(), digest_size=4).digest(), "big")
        for token in tokens(text)
    )
    norm = sqrt(sum(count * count for count in counts.values()))
    indices = sorted(counts)
    return SparseVector(indices=indices, values=[counts[index] / norm for index in indices] if norm else [])


def _search_text(chunk: Chunk) -> str:
    return " ".join(filter(None, [chunk.section, chunk.excerpt]))


def _hit(chunk, score):
    return KnowledgeHit(document=chunk.document, chunk_id=chunk.chunk_id, excerpt=chunk.excerpt,
                        score=round(float(score), 6), profile=chunk.profile,
                        section=chunk.section, locator=chunk.locator, source=chunk.source, media=chunk.media)


def _bm25(topic, chunks):
    query = set(tokens(topic))
    terms = {i: Counter(tokens(_search_text(chunk))) for i, chunk in chunks.items()}
    if not terms or not query:
        return {}
    average = sum(sum(c.values()) for c in terms.values()) / len(terms)
    if not average:
        return {}
    idf = {term: log(1 + (len(terms) - (df := sum(term in c for c in terms.values())) + .5) / (df + .5))
           for term in query}
    scores = {}
    for i, counts in terms.items():
        norm = 1.2 * (.25 + .75 * sum(counts.values()) / average)
        score = sum(idf[t] * counts[t] * 2.2 / (counts[t] + norm) for t in query if counts[t])
        if score > 0:
            scores[i] = score
    return scores


def _exact_refs(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return set(re.findall(r"\bart(?:igo)?\.?\s*(\d+(?:-[a-z])?)(?:o|°)?(?![\w-])", normalized))


def _overview(chunks, limit):
    # Deterministic coverage sampling, not a full-document summary or relevance score.
    # Select distinct section representatives first, then evenly space across the document(s).
    candidates = []
    seen = set()
    for chunk in chunks:
        key = (chunk.document, chunk.section or chunk.locator.split(" line ")[0])
        if key not in seen:
            seen.add(key)
            candidates.append(chunk)
    if len(candidates) < limit:
        candidates = list(chunks)
    if len(candidates) <= limit:
        return [_hit(chunk, 0) for chunk in candidates]
    indices = [round(i * (len(candidates) - 1) / (limit - 1)) for i in range(limit)] if limit > 1 else [0]
    return [_hit(candidates[i], 0) for i in indices]


def _section_summary(chunks, limit):
    """Extract one salient original sentence per section after scanning all chunks."""
    groups = {}
    for chunk in chunks:
        key = (chunk.document, chunk.section or chunk.locator.split(" line ")[0])
        groups.setdefault(key, []).append(chunk)
    selected = list(groups.values())
    if len(selected) > limit:
        selected = [selected[round(i * (len(selected) - 1) / (limit - 1))]
                    for i in range(limit)] if limit > 1 else selected[:1]
    result = []
    for group in selected:
        # Map every section's chunks to word frequencies, then select extractive evidence.
        frequencies = Counter(token for chunk in group for token in tokens(chunk.excerpt) if len(token) > 3)
        candidates = []
        for chunk in group:
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", chunk.excerpt):
                sentence = sentence.strip()
                # Exclude standalone heading lines when possible; never invent sentences.
                if len(sentence) < 25 or sentence.startswith("#"):
                    continue
                terms = set(tokens(sentence))
                salience = sum(log(1 + frequencies[t]) for t in terms if t in frequencies) / sqrt(max(len(terms), 1))
                candidates.append((salience, chunk, sentence))
        if candidates:
            _, chunk, sentence = max(candidates, key=lambda item: item[0])
            hit = _hit(chunk, 0)
            hit.excerpt = sentence[:500]
            result.append(hit)
        else:
            hit = _hit(group[0], 0)
            hit.excerpt = hit.excerpt[:500]
            result.append(hit)
    return result


def retrieve_knowledge(topic: str, directory: Path | None = None, limit: int = 4, *,
                       profile: ProfileSelector | None = None, strategy: Strategy = "search") -> list[KnowledgeHit]:
    """Profile-aware retrieval with cosine, BM25 or hybrid reciprocal rank fusion."""
    from contextlib import nullcontext
    import duckdb
    from filelock import FileLock, Timeout
    from qdrant_client import QdrantClient, models
    from .storage import state_directory
    from .embeddings import OllamaEmbeddings

    load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)
    directory = directory if directory is not None else Path(os.getenv("STARTER_KNOWLEDGE_DIR", "knowledge"))
    access = assert_action("knowledge","generate")
    decision = resolve_route(topic, profile, strategy)
    profile, strategy = decision.profile, decision.strategy
    if not 1 <= limit <= (20 if strategy == "summary" else 5):
        raise ValueError("Knowledge hit limit must be 1–5 (1–20 for summaries).")
    if profile is not None and profile not in PROFILES or strategy not in {"search", "overview", "summary", "graph", "agentic"}:
        raise ConfigurationError("Unknown knowledge profile or strategy.")
    if strategy == "agentic":
        from .agentic.retriever import retrieve_agentic
        return retrieve_agentic(topic, directory, limit, profile=profile).hits
    mode = "bm25" if access else os.getenv("STARTER_RETRIEVAL_MODE", "lexical")
    if mode not in {"lexical", "semantic", "bm25", "hybrid"}:
        raise ConfigurationError("Retrieval mode must be lexical, semantic, bm25 or hybrid.")
    chunks = build_chunks(directory)
    if not chunks:
        if access:
            return []
        raise ConfigurationError("No readable knowledge chunks were found.")
    all_chunks = dict(enumerate(chunks, 1))
    eligible = {i: chunk for i, chunk in all_chunks.items() if profile is None or chunk.profile == profile}
    if not eligible:
        return []
    if strategy == "overview":
        return _overview(list(eligible.values()), limit)
    if strategy == "summary":
        return _section_summary(list(eligible.values()), limit)
    graph_hits = []
    if strategy == "graph":
        from .graph.index import GraphIndex
        with observe("graph-retrieval", **{"starter.graph_hops": 2}) as metrics:
            graph = GraphIndex(list(eligible.values()))
            walk = graph.walk(topic)
            metrics["starter.graph_nodes"] = len(graph.nodes)
            metrics["starter.graph_relations"] = len(graph.relations)
            metrics["starter.graph_matches"] = len(walk.evidence)
            for chunk_id, depth, reason in walk.evidence[:limit]:
                hit = _hit(graph.chunks[chunk_id], 1 / (1 + depth))
                hit.graph_hops, hit.graph_reason = depth, reason
                graph_hits.append(hit)
        if len(graph_hits) >= limit:
            return graph_hits
    options = RetrievalOptions() if access else RetrievalOptions.from_env()
    with observe("chunk-units", **{"starter.chunking": options.chunking,
                                  "starter.parent_child": options.parent_child}) as metrics:
        units = build_units(chunks, options)
        metrics["starter.unit_count"] = len(units)
    chunks = [unit.search for unit in units]
    all_chunks = dict(enumerate(chunks, 1))
    eligible = {i: chunk for i, chunk in all_chunks.items() if profile is None or chunk.profile == profile}
    bm25 = _bm25(topic, eligible) if mode in {"bm25", "hybrid"} else {}
    dense = mode in {"semantic", "hybrid"}
    encoder = OllamaEmbeddings() if dense else None
    query = encoder.encode([topic])[0] if encoder else (lexical_vector(topic) if mode == "lexical" else None)
    if mode == "lexical" and not query.indices:
        return graph_hits
    vector_scores = {}
    if mode != "bm25":
        # Persist one full-corpus index; profile selection never rebuilds it.
        vector_name = "semantic" if dense else "lexical"
        fingerprint = sha256(repr(("v2.6", vector_name, options.parent_child, encoder.model if encoder else None,
                                   encoder.url if encoder else None, len(query) if encoder else None,
                                   [(unit.search, unit.evidence.chunk_id) for unit in units])).encode()).hexdigest()
        state = state_directory()
        lock = FileLock(str(state / "knowledge.lock"), timeout=30) if state else nullcontext()
        try:
            with lock:
                db = duckdb.connect(str(state / "knowledge.duckdb") if state else ":memory:")
                try:
                    client = QdrantClient(path=str(state / "qdrant")) if state else QdrantClient(":memory:")
                    try:
                        db.execute("CREATE TABLE IF NOT EXISTS index_version (fingerprint VARCHAR)")
                        version = db.execute("SELECT fingerprint FROM index_version").fetchone()
                        valid = (version == (fingerprint,) and client.collection_exists("knowledge")
                                 and client.count("knowledge", exact=True).count == len(chunks))
                        if not valid:
                            db.execute("DELETE FROM index_version")
                            if client.collection_exists("knowledge"):
                                client.delete_collection("knowledge")
                            if encoder:
                                vectors = encoder.encode([_search_text(chunk) for chunk in chunks])
                                if any(len(v) != len(query) for v in vectors):
                                    raise ConfigurationError("Embedding dimensions changed; check model configuration.")
                                client.create_collection("knowledge", vectors_config={"semantic": models.VectorParams(size=len(query), distance=models.Distance.COSINE)})
                            else:
                                vectors = [lexical_vector(_search_text(chunk)) for chunk in chunks]
                                client.create_collection("knowledge", vectors_config={}, sparse_vectors_config={"lexical": models.SparseVectorParams()})
                            client.upsert("knowledge", [models.PointStruct(id=i, vector={vector_name: v})
                                                         for i, v in enumerate(vectors, 1)], wait=True)
                            db.execute("BEGIN TRANSACTION")
                            db.execute("DROP TABLE IF EXISTS chunks")
                            db.execute("CREATE TABLE chunks (point_id INTEGER PRIMARY KEY, document VARCHAR, chunk_id VARCHAR, excerpt VARCHAR, profile VARCHAR, section VARCHAR, locator VARCHAR, parent_chunk_id VARCHAR, parent_locator VARCHAR, source_json VARCHAR, media_json VARCHAR)")
                            db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                                (i, c.document, c.chunk_id, c.excerpt, c.profile, c.section, c.locator,
                                 units[i-1].evidence.chunk_id, units[i-1].evidence.locator,
                                 c.source.model_dump_json() if c.source else None,
                                 c.media.model_dump_json() if c.media else None)
                                for i, c in all_chunks.items()])
                            db.execute("INSERT INTO index_version VALUES (?)", [fingerprint])
                            db.execute("COMMIT")
                        hits = client.query_points("knowledge", query=query, using=vector_name, limit=len(chunks)).points
                        query_tokens = set(tokens(topic))
                        vector_scores = {h.id: float(h.score) for h in hits if h.id in eligible and h.score > 0
                                         and (dense or query_tokens.intersection(tokens(_search_text(eligible[h.id]))))}
                    finally:
                        client.close()
                finally:
                    db.close()
        except Timeout:
            raise ConfigurationError("Knowledge index is busy; retry later.") from None
    if mode == "hybrid":
        scores = {}
        for ranking in (bm25, vector_scores):
            for rank, i in enumerate(sorted(ranking, key=lambda i: (-ranking[i], i)), 1):
                scores[i] = scores.get(i, 0) + 1 / (60 + rank)
    else:
        scores = bm25 if mode == "bm25" else vector_scores
    references = _exact_refs(topic)
    def order(i):
        exact = bool(references & _exact_refs(_search_text(eligible[i]))) if eligible[i].profile == "legal" else False
        return (-int(exact), -scores[i], i)
    # Keep the strongest matching child per parent before reranking, so a single
    # parent cannot consume all top-K slots. Exact legal references retain priority.
    ranked = []
    seen = set()
    for i in sorted(scores, key=order):
        parent = units[i-1].evidence
        key = (parent.document, parent.chunk_id)
        if key not in seen:
            seen.add(key)
            ranked.append(i)
    rerank_scores = {}
    if options.rerank != "none" and ranked:
        pool = ranked[:min(20, len(ranked))]
        if options.rerank == "tei":
            with observe("rerank", **{"langfuse.observation.type": "chain", "starter.mode": "tei",
                                      "starter.candidates": len(pool)}):
                remote = tei_scores(topic, [_search_text(eligible[i]) for i in pool])
            rerank_scores = {i: remote[position] for position,i in enumerate(pool)}
        else:
            # Bounded local second-stage ranking: term coverage + heading match +
            # phrase bonus + reciprocal first-stage rank. Not a learned model.
            terms = set(tokens(topic))
            phrase = " ".join(tokens(topic))
            for rank,i in enumerate(pool,1):
                text = " ".join(tokens(_search_text(eligible[i])))
                coverage = len(terms.intersection(tokens(text))) / max(len(terms),1)
                heading = len(terms.intersection(tokens(eligible[i].section))) / max(len(terms),1)
                rerank_scores[i] = coverage + .5 * heading + .25 * bool(phrase and phrase in text) + .2/rank
        ranked = sorted(pool, key=lambda i: (order(i)[0], -rerank_scores[i], order(i)[1], i)) + ranked[len(pool):]
    result = list(graph_hits)
    existing = {(hit.document, hit.chunk_id) for hit in result}
    for i in ranked:
        if len(result) >= limit:
            break
        unit = units[i-1]
        hit = _hit(unit.evidence, scores[i])
        if (hit.document, hit.chunk_id) in existing:
            continue
        existing.add((hit.document, hit.chunk_id))
        if unit.search != unit.evidence:
            hit.matched_chunk_id = unit.search.chunk_id
            hit.matched_excerpt = unit.search.excerpt
            hit.matched_locator = unit.search.locator
        if i in rerank_scores:
            hit.rerank_score = round(rerank_scores[i],6)
        result.append(hit)
    return result
