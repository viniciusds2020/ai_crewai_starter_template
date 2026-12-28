"""Bounded synthetic scenarios, never arbitrary records or model prompts."""
from typing import Annotated, Literal
from pydantic import Field, model_validator
from ..automation.contracts import Strict, RecordId
from ..workflows.contracts import Version
from ..processes.contracts import ProcessId

Fixture=Literal["ready","review","blocked","mixed"]
Terminal=Literal["completed","rejected","failed"]
Count=Annotated[int,Field(strict=True,ge=0,le=3)]
class Counts(Strict):
    ready:Count
    review:Count
    blocked:Count

class Scenario(Strict):
    name:RecordId
    fixtures:dict[RecordId,Fixture]=Field(min_length=1,max_length=12)
    approvals:dict[RecordId,Literal["approve","reject"]]=Field(default_factory=dict,max_length=12)
    agents:dict[RecordId,Literal["approved","rejected","failed"]]=Field(default_factory=dict,max_length=2)
    expected_path:tuple[RecordId,...]=Field(min_length=1,max_length=12)
    expected_status:Terminal
    expected_results:dict[RecordId,Counts]=Field(min_length=1,max_length=12)

class Run(Strict):
    workflow_id:ProcessId
    version:Version
    event_id:RecordId
    scenarios:tuple[Scenario,...]=Field(min_length=1,max_length=16)
    assumed_agent_job_brl_cents:Annotated[int,Field(strict=True,ge=0,le=1000000)]|None=None

    @model_validator(mode="after")
    def unique(self):
        if len({s.name for s in self.scenarios})!=len(self.scenarios):
            raise ValueError("Duplicate scenario name.")
        return self

class Ref(Strict):
    report_id:ProcessId

class Review(Ref):
    digest:Annotated[str,Field(pattern=r"^[a-f0-9]{64}$")]
    decision:Literal["publish","reject","revoke"]
