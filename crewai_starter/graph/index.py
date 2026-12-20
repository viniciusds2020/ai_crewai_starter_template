"""Extract evidence-backed typed entities and explicit relationships; no LLM."""
from collections import defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
import re
import unicodedata

from ..chunking import Chunk
from ..settings import ConfigurationError

KINDS = {"service", "system", "database", "api", "endpoint", "ticket", "team",
         "policy", "law", "article", "document", "procedure", "equipment",
         "error", "concept", "symbol", "table", "dataset", "person", "organization"}
PREDICATES = {"depends_on", "calls", "implements", "references", "owned_by",
              "governed_by", "part_of", "resolves", "related_to", "uses",
              "produces", "consumes", "contains", "applies_to", "supersedes"}
MAX_NODES = 4096
MAX_RELATIONS = 8192
MAX_MENTIONS = 16384
MAX_WALK_NODES = 40
MAX_WALK_EDGES = 40
MAX_SEEDS = 8
MAX_FANOUT = 12
MAX_HOPS = 3
ENTITY = r"([A-Za-z_]+):([^\[\]\r\n|]{1,100})"
TAG = re.compile(r"\[\[" + ENTITY + r"\]\]")
TRIPLE = re.compile(r"^\s*KG:\s*" + ENTITY + r"\s*\|\s*([a-z_]+)\s*\|\s*" + ENTITY + r"\s*$")
TICKET = re.compile(r"\b[A-Z][A-Z0-9]{1,14}-[1-9][0-9]{0,8}\b")
ENDPOINT = re.compile(r"^\s*#{1,6}\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE)\s+(/[^\s]{1,90})\s*$", re.M)
SYMBOL = re.compile(r"^\s*##\s+([A-Za-z_][A-Za-z_0-9]*)\s+\(source line \d+\)\s*$", re.M)

def canonical(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())

@dataclass(frozen=True)
class Entity:
    id: str
    kind: str
    name: str
    alias: str

@dataclass(frozen=True)
class Relation:
    subject: str
    predicate: str
    object: str
    evidence: str  # original chunk ID

@dataclass
class Walk:
    seeds: tuple[str, ...]
    distance: dict[str, int]
    relations: list[Relation]
    evidence: list[tuple[str, int, str]]
    truncated: bool

class GraphIndex:
    def __init__(self, chunks: list[Chunk]):
        self.chunks = {c.chunk_id: c for c in chunks}
        self.nodes: dict[str, Entity] = {}
        self.mentions: dict[str, set[str]] = defaultdict(set)
        self.adjacency: dict[str, list[Relation]] = defaultdict(list)
        self.relations: set[Relation] = set()
        self.mention_count = 0
        for chunk in chunks:
            self._extract(chunk)

    def _node(self, kind, name, chunk, *, scope=None):
        kind, name = canonical(kind), name.strip()
        if kind not in KINDS or not name or len(name) > 100 or any(ord(c) < 32 for c in name):
            return None
        # Explicit typed tags intentionally resolve across documents. Automatically
        # extracted endpoints and code symbols are document scoped to avoid false joins.
        identity = (kind, canonical(name), scope)
        node_id = sha256(repr(identity).encode()).hexdigest()[:32]
        if node_id not in self.nodes:
            if len(self.nodes) >= MAX_NODES:
                raise ConfigurationError("Knowledge graph exceeds entity limit.")
            label = f"{scope}::{name}" if scope else name
            self.nodes[node_id] = Entity(node_id, kind, label, name)
        if chunk.chunk_id not in self.mentions[node_id]:
            self.mention_count += 1
            if self.mention_count > MAX_MENTIONS:
                raise ConfigurationError("Knowledge graph exceeds mention limit.")
            self.mentions[node_id].add(chunk.chunk_id)
        return node_id

    def _extract(self, chunk):
        if chunk.media and chunk.media.kind == "vision_caption":
            return  # generated descriptions are not graph assertions
        text = chunk.excerpt
        for kind, name in TAG.findall(text):
            self._node(kind, name, chunk)
        for line in text.splitlines():
            match = TRIPLE.fullmatch(line)
            if not match:
                continue
            kind_a, name_a, predicate, kind_b, name_b = match.groups()
            # Unsupported predicates or entity types are not assertions.
            if predicate not in PREDICATES or canonical(kind_a) not in KINDS or canonical(kind_b) not in KINDS:
                continue
            a = self._node(kind_a, name_a, chunk)
            b = self._node(kind_b, name_b, chunk)
            if not a or not b:
                continue
            relation = Relation(a, predicate, b, chunk.chunk_id)
            if relation not in self.relations:
                if len(self.relations) >= MAX_RELATIONS:
                    raise ConfigurationError("Knowledge graph exceeds relationship limit.")
                self.relations.add(relation)
                self.adjacency[a].append(relation)
                if a != b:
                    self.adjacency[b].append(relation)
        # Issue keys are global only when explicitly tagged. Automatic identifiers
        # stay document-scoped to avoid merging tickets from different tenants.
        for key in TICKET.findall(text):
            self._node("ticket", key, chunk, scope=chunk.document)
        if chunk.profile == "api":
            for method, route in ENDPOINT.findall(text):
                self._node("endpoint", method + " " + route, chunk, scope=chunk.document)
        if chunk.profile == "code":
            for name in SYMBOL.findall(text):
                self._node("symbol", name, chunk, scope=chunk.document)

    def seeds(self, topic):
        query = canonical(topic)
        found = []
        for node in self.nodes.values():
            alias = canonical(node.alias)
            if re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", query):
                found.append(node)
        # Prefer most specific names; deterministic ordering for homonyms.
        found.sort(key=lambda n: (-len(n.alias), n.kind, n.id))
        return tuple(n.id for n in found[:MAX_SEEDS]), len(found) > MAX_SEEDS

    def walk(self, topic: str, hops: int = 2):
        if type(hops) is not int or not 0 <= hops <= MAX_HOPS:
            raise ValueError("Invalid graph hop limit.")
        seeds, truncated = self.seeds(topic)
        distance = {seed: 0 for seed in seeds}
        queue = deque(seeds)
        relations = []
        seen_relations = set()
        evidence = []
        seen_chunks = set()

        def add_evidence(chunk_id, depth, reason):
            if chunk_id not in seen_chunks:
                seen_chunks.add(chunk_id)
                evidence.append((chunk_id, depth, reason))

        # Traverse both directions for discovery, retain original edge direction.
        # A bounded BFS includes the supporting edge chunk before expanding further.
        while queue:
            node = queue.popleft()
            depth = distance[node]
            if depth >= hops:
                continue
            adjacent = sorted(self.adjacency[node], key=lambda r: (r.predicate, r.subject, r.object, r.evidence))
            if len(adjacent) > MAX_FANOUT:
                truncated = True
            for edge in adjacent[:MAX_FANOUT]:
                other = edge.object if edge.subject == node else edge.subject
                if edge in seen_relations:
                    continue
                if len(relations) >= MAX_WALK_EDGES or (other not in distance and len(distance) >= MAX_WALK_NODES):
                    truncated = True
                    continue
                seen_relations.add(edge)
                relations.append(edge)
                add_evidence(edge.evidence, depth + 1, "relationship")
                if other not in distance:
                    distance[other] = depth + 1
                    queue.append(other)
        # Retrieve mentions of reached entities, not speculative relations. Round
        # robin prevents one frequently mentioned entity monopolizing the results.
        mention_lists = [(node, sorted(self.mentions[node])) for node in distance]
        for i in range(max((len(ids) for _, ids in mention_lists), default=0)):
            for node, ids in mention_lists:
                if i < len(ids):
                    add_evidence(ids[i], distance[node], "entity_mention")
        return Walk(seeds, distance, relations, evidence, truncated)
