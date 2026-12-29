"""Small, strictly typed specialist output and review requests."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

ID=Annotated[str,Field(pattern=r"^[a-f0-9]{32}$")]
Event=Annotated[str,Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Role=Literal["quality","governance","operations"]
ROLES=("quality","governance","operations")
Evidence=Literal["coverage","checks","simulated_outcomes","estimated_cost","limitations"]
class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True,frozen=True)

class Finding(Strict):
    evidence:Evidence
    severity:Literal["low","medium","high"]
    recommendation:str=Field(min_length=1,max_length=300)

class Assessment(Strict):
    verdict:Literal["no_issue_observed","revise","escalate"]
    findings:tuple[Finding,...]=Field(default=(),max_length=5)
    @model_validator(mode="after")
    def needs_findings(self):
        if self.verdict!="no_issue_observed" and not self.findings:
            raise ValueError("Explain the recommendation with evidence.")
        return self

class SpecialistDraft(Strict):
    job_id:ID
    specialist:Role
    assessment:Assessment

class Create(Strict):
    report_id:ID
    event_id:Event

class Ref(Strict):
    case_id:ID

class Retry(Ref):
    specialist:Role
    event_id:Event
    confirm_paid_retry:Literal[True]

class Review(Ref):
    digest:Annotated[str,Field(pattern=r"^[a-f0-9]{64}$")]
    decision:Literal["acknowledge","request_changes"]
