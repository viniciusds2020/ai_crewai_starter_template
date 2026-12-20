"""Explicit context bundle shared between retrieval, flow and native CrewAI tasks."""
import json
from pydantic import BaseModel, Field
from .knowledge import KnowledgeHit, retrieve_knowledge
from .agentic.retriever import AgenticReport, retrieve_agentic
from .memory import MemoryNote
from .chunking import Strategy
from .routing import ProfileSelector, RouteDecision, resolve_route


class RetrievalContext(BaseModel):
    knowledge: list[KnowledgeHit] = Field(default_factory=list)
    memory: list[MemoryNote] = Field(default_factory=list)
    private_mode: bool = False
    strategy: Strategy = "search"
    route: RouteDecision | None = None
    agentic_report: AgenticReport | None = None

    @property
    def restricted(self) -> bool:
        return self.private_mode or bool(self.knowledge or self.memory)

    def knowledge_json(self) -> str:
        return json.dumps([hit.model_dump() for hit in self.knowledge], ensure_ascii=False)

    def memory_json(self) -> str:
        return json.dumps([note.model_dump() for note in self.memory], ensure_ascii=False)


def prepare_context(topic: str, *, use_knowledge: bool = False,
                    memory_notes: list[MemoryNote] | None = None,
                    knowledge_profile: ProfileSelector | None = None, knowledge_strategy: Strategy = "search") -> RetrievalContext:
    route = resolve_route(topic, knowledge_profile, knowledge_strategy) if use_knowledge else None
    strategy = route.strategy if route else knowledge_strategy
    agentic = retrieve_agentic(topic, profile=route.profile) if route and strategy == "agentic" else None
    hits = agentic.hits if agentic else retrieve_knowledge(topic, profile=route.profile, strategy=strategy,
                              limit=20 if strategy == "summary" else 4) if route else []
    return RetrievalContext(knowledge=hits, memory=memory_notes or [],
                            private_mode=use_knowledge or memory_notes is not None, strategy=strategy, route=route,
                            agentic_report=agentic.report if agentic else None)
