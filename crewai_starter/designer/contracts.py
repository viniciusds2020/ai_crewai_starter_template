"""Natural-language request and explicit typed bindings."""
from pydantic import BaseModel,ConfigDict,Field,model_validator
from .intent import Intent
from ..automation.contracts import AutomationRequest,RecordId
from ..agent_studio.contracts import AgentRef

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True,frozen=True)

class Describe(Strict):
    description:str=Field(min_length=1,max_length=500)

class PlanJob(Describe):
    event_id:RecordId

class Compile(Strict):
    description:str|None=Field(default=None,min_length=1,max_length=500)
    planning_job_id:str|None=Field(default=None,pattern=r"^[0-9a-f]{32}$")
    intent:Intent
    automation:AutomationRequest
    agent_topic:str|None=Field(default=None,min_length=1,max_length=500)
    agent:AgentRef|None=None

    @model_validator(mode="after")
    def origin(self):
        if (self.description is None)==(self.planning_job_id is None):raise ValueError("Provide exactly one proposal source.")
        return self
