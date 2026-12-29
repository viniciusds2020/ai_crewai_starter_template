from typing import Annotated,Literal
from pydantic import BaseModel,ConfigDict,Field

ID=Annotated[str,Field(pattern=r"^[a-f0-9]{32}$")]
Digest=Annotated[str,Field(pattern=r"^[a-f0-9]{64}$")]
Event=Annotated[str,Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Code=Literal["collect_history","investigate_failures","review_human_wait","review_agent_wait","review_exceptions","validate_cost_coverage","repair_trace_coverage"]

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True,frozen=True)

class Window(Strict):
    days:Literal[7,30,90]=30

class Report(Window):
    workflow_id:ID
    version:Annotated[int,Field(ge=1,le=20)]

class Propose(Report):
    event_id:Event
    recommendation:Code
    evidence_digest:Digest

class Ref(Strict):
    proposal_id:ID

class Decision(Ref):
    digest:Digest
    decision:Literal["acknowledge","request_changes"]
