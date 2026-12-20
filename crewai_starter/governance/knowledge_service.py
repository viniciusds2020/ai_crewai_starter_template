"""Bounded read-only knowledge retrieval for REST/MCP and governed callers."""
from pydantic import BaseModel,ConfigDict,Field,model_validator
from ..chunking import Profile,Strategy
from ..knowledge import KnowledgeHit,retrieve_knowledge
from .policy import assert_action
from ..agentic.retriever import AgenticReport, retrieve_agentic

class KnowledgeRequest(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    topic:str=Field(min_length=1,max_length=500)
    profile:Profile|None=None
    strategy:Strategy="search"
    limit:int=Field(default=4,ge=1,le=20,strict=True)

    @model_validator(mode="after")
    def valid_limit(self):
        if self.strategy!="summary" and self.limit>5:
            raise ValueError("Search limit is five")
        return self

class KnowledgeResult(BaseModel):
    hits:list[KnowledgeHit]
    agentic_report:AgenticReport|None=None

def query_knowledge(request:KnowledgeRequest):
    assert_action("knowledge")
    if request.strategy=="agentic":
        result=retrieve_agentic(request.topic,profile=request.profile,limit=request.limit)
        return KnowledgeResult(hits=result.hits,agentic_report=result.report)
    return KnowledgeResult(hits=retrieve_knowledge(request.topic,profile=request.profile,strategy=request.strategy,limit=request.limit))
