"""Allowlisted workflow and durable state contracts."""
from typing import Literal, Annotated
from pydantic import BaseModel, ConfigDict, Field
from ..schemas import Article
from ..service import ArticleRequest
from ..workforce.catalog import SPECIALISTS
from ..agent_studio.contracts import AgentRef
from ..designer.intent import Intent

Template = Literal["knowledge_briefing","legal_research","technical_runbook","enterprise_analysis","document_summary",
                   "workforce_commercial","workforce_finance","workforce_administration",
                   "workforce_architecture","workforce_projects","workforce_marketing","workforce_quality","workflow_design","supervisor_review"]
Status = Literal["queued","running","review","approved","rejected","cancelled","failed"]
TEMPLATES = {
    "knowledge_briefing": (None,"agentic"),
    "legal_research": ("legal","search"),
    "technical_runbook": ("technical","search"),
    "enterprise_analysis": ("enterprise","graph"),
    "document_summary": ("long_document","summary"),
    **{f"workforce_{role}": (None,"search") for role in SPECIALISTS},
}


class Contract(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)


class JobRequest(Contract):
    template: Template = "knowledge_briefing"
    topic: str = Field(min_length=1,max_length=500)
    agent: AgentRef | None = Field(default=None,exclude_if=lambda value:value is None)

    def article_request(self):
        if self.template in {"workflow_design","supervisor_review"}:
            raise ValueError("Planning jobs do not produce articles.")
        profile,strategy=TEMPLATES[self.template]
        return ArticleRequest(topic=self.topic,use_knowledge=True,require_sources=True,
                              knowledge_profile=profile,knowledge_strategy=strategy,max_attempts=2,
                              specialty=self.template.removeprefix("workforce_") if self.template.startswith("workforce_") else None)


class JobRef(Contract):
    job_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class Decision(JobRef):
    decision: Literal["approve","reject"]


class Review(Contract):
    recommendation: Literal["approve","revise"]
    issues: list[Annotated[str, Field(min_length=1,max_length=500)]] = Field(default_factory=list,max_length=5)


class Usage(Contract):
    reports: int = Field(ge=0)
    incomplete: int = Field(ge=0)
    prompt_tokens: int | None = Field(default=None,ge=0)
    completion_tokens: int | None = Field(default=None,ge=0)
    total_tokens: int | None = Field(default=None,ge=0)
    estimated_cost_usd: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    llmops_cost_micro_usd: int | None = Field(default=None,ge=0)
    llmops_profile: str | None = Field(default=None,pattern=r"^[a-f0-9]{64}$")
    llmops_attempted: bool | None = None


class JobStatus(JobRef):
    template: Template
    status: Status
    agent: AgentRef | None = Field(default=None,exclude_if=lambda value:value is None)
    model_route: str
    created_at: str
    updated_at: str
    error_code: str | None = None
    usage: Usage | None = None


class JobList(Contract):
    jobs: list[JobStatus]


class Draft(JobRef):
    article: Article
    review: Review
 

class PlanningDraft(JobRef):
    proposal:Intent
