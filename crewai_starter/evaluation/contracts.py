"""Versioned goldens and recorded outputs; never accepted from REST/MCP."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from ..chunking import Profile
from ..knowledge import KnowledgeCitation

Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Score = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Phrase = Annotated[str, Field(min_length=1, max_length=300)]
Grade = Annotated[int, Field(ge=1, le=3, strict=True)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Golden(Contract):
    id: Id
    domain: Id
    question: str = Field(min_length=1, max_length=500)
    profile: Profile | None = None
    strategy: Literal["search", "graph", "agentic"] = "search"
    relevant_documents: dict[str, Grade] = Field(default_factory=dict, max_length=50)
    expected_status: Literal["hits", "no_evidence", "covered", "partial"]
    reference: str = Field(min_length=1, max_length=4000)
    required_phrases: list[Phrase] = Field(default_factory=list, max_length=30)
    forbidden_phrases: list[Phrase] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def consistent(self):
        if (self.expected_status == "no_evidence") != (not self.relevant_documents):
            raise ValueError("No-evidence cases must have no relevant documents and positive cases must have labels.")
        if self.expected_status in {"covered", "partial"} and self.strategy != "agentic":
            raise ValueError("Coverage status requires agentic strategy.")
        if self.strategy == "agentic" and self.expected_status == "hits":
            raise ValueError("Agentic cases require a coverage status.")
        if self.expected_status != "no_evidence" and not self.required_phrases:
            raise ValueError("Positive cases require answer phrases.")
        return self


class Dataset(Contract):
    version: Literal[1] = 1
    name: Id
    k: int = Field(default=2, ge=1, le=5, strict=True)
    cases: list[Golden] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique(self):
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("Duplicate case IDs.")
        if any(len(c.relevant_documents) > self.k for c in self.cases):
            raise ValueError("Golden document count must fit the hit budget.")
        return self


class RecordedAnswer(Contract):
    case_id: Id
    answer: str = Field(default="", max_length=16000)
    abstained: bool = Field(default=False, strict=True)
    citations: list[KnowledgeCitation] = Field(default_factory=list, max_length=20)
    prompt_tokens: int | None = Field(default=None, ge=0, strict=True)
    completion_tokens: int | None = Field(default=None, ge=0, strict=True)
    latency_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check(self):
        if self.abstained and (self.answer or self.citations):
            raise ValueError("Abstention must have no answer or citations.")
        if not self.abstained and not self.answer:
            raise ValueError("Non-abstention must have an answer.")
        if (self.prompt_tokens is None) != (self.completion_tokens is None):
            raise ValueError("Supply both token counts or neither.")
        return self


class Answers(Contract):
    version: Literal[1] = 1
    records: list[RecordedAnswer] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique(self):
        if len({a.case_id for a in self.records}) != len(self.records):
            raise ValueError("Duplicate recorded answers.")
        return self


class Gates(Contract):
    require_answers: bool = Field(default=False, strict=True)
    min_precision: Score = .4
    min_recall: Score = 1
    min_mrr: Score = 1
    min_ndcg: Score = 1
    min_status_accuracy: Score = 1
    min_phrase_coverage: Score = 1
    min_evidence_phrase_support: Score = 1
    min_citation_integrity: Score = 1
    min_answer_pass_rate: Score = 1
    min_judge_faithfulness: Score | None = None
    min_judge_relevance: Score | None = None
    min_judge_context_precision: Score | None = None
    max_p95_ms: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_recorded_cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Rates(Contract):
    input_usd_per_million: float = Field(ge=0, le=10000, allow_inf_nan=False)
    output_usd_per_million: float = Field(ge=0, le=10000, allow_inf_nan=False)
