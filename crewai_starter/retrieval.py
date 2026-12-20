"""Explicit context bundle shared between retrieval, flow and native CrewAI tasks."""
import json
from pydantic import BaseModel, Field
from .knowledge import KnowledgeHit, retrieve_knowledge
from .memory import MemoryNote


class RetrievalContext(BaseModel):
    knowledge: list[KnowledgeHit] = Field(default_factory=list)
    memory: list[MemoryNote] = Field(default_factory=list)
    private_mode: bool = False

    @property
    def restricted(self) -> bool:
        return self.private_mode or bool(self.knowledge or self.memory)

    def knowledge_json(self) -> str:
        return json.dumps([hit.model_dump() for hit in self.knowledge], ensure_ascii=False)

    def memory_json(self) -> str:
        return json.dumps([note.model_dump() for note in self.memory], ensure_ascii=False)


def prepare_context(topic: str, *, use_knowledge: bool = False,
                    memory_notes: list[MemoryNote] | None = None) -> RetrievalContext:
    hits = retrieve_knowledge(topic) if use_knowledge else []
    return RetrievalContext(knowledge=hits, memory=memory_notes or [],
                            private_mode=use_knowledge or memory_notes is not None)
