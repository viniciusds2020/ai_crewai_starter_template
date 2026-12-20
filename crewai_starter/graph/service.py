"""Read-only inspection boundary; profile filtering precedes graph extraction."""
import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field
from ..chunking import Profile, build_chunks
from ..knowledge import KnowledgeCitation, KnowledgeHit, _hit
from ..observability import observe
from .index import GraphIndex

class GraphRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    topic: str = Field(min_length=1, max_length=500)
    profile: Profile | None = None
    hops: int = Field(default=2, ge=0, le=3, strict=True)
    limit: int = Field(default=10, ge=1, le=20, strict=True)

class GraphNode(BaseModel):
    id: str
    kind: str
    name: str
    distance: int
    evidence: list[KnowledgeCitation]

class GraphEdge(BaseModel):
    subject: str
    predicate: str
    object: str
    evidence: KnowledgeCitation

class GraphResult(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    seeds: list[str]
    evidence: list[KnowledgeHit]
    total_nodes: int
    total_relationships: int
    truncated: bool

def citation(chunk):
    return KnowledgeCitation(document=chunk.document, chunk_id=chunk.chunk_id,
                             profile=chunk.profile, section=chunk.section,
                             locator=chunk.locator, source=chunk.source, media=chunk.media)

def query_graph(request: GraphRequest) -> GraphResult:
    from ..governance.policy import assert_action
    assert_action("graph")
    load_dotenv(Path.cwd() / ".env", override=False)
    directory = Path(os.getenv("STARTER_KNOWLEDGE_DIR", "knowledge"))
    chunks = [c for c in build_chunks(directory) if request.profile is None or c.profile == request.profile]
    with observe("graph-inspection", **{"starter.graph_hops":request.hops}) as metrics:
        graph = GraphIndex(chunks)
        walk = graph.walk(request.topic, request.hops)
        metrics["starter.graph_nodes"] = len(graph.nodes)
        metrics["starter.graph_relations"] = len(graph.relations)
        nodes = [GraphNode(id=node, kind=graph.nodes[node].kind, name=graph.nodes[node].name,
                           distance=depth, evidence=[citation(graph.chunks[cid]) for cid in sorted(graph.mentions[node])[:3]])
                 for node, depth in walk.distance.items()]
        edges = [GraphEdge(subject=e.subject, predicate=e.predicate, object=e.object,
                           evidence=citation(graph.chunks[e.evidence])) for e in walk.relations]
        evidence = []
        for cid, depth, reason in walk.evidence[:request.limit]:
            hit = _hit(graph.chunks[cid], 1 / (1 + depth))
            hit.graph_hops, hit.graph_reason = depth, reason
            evidence.append(hit)
        return GraphResult(nodes=nodes, edges=edges, seeds=list(walk.seeds), evidence=evidence,
                           total_nodes=len(graph.nodes), total_relationships=len(graph.relations),
                           truncated=walk.truncated or len(walk.evidence) > request.limit or
                           any(len(graph.mentions[n]) > 3 for n in walk.distance))
