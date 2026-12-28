"""Bounded conversation commands; no executable payload or invented records."""
from typing import Literal, Annotated
from pydantic import Field, model_validator
from ..designer.contracts import Strict
from ..designer.intent import Intent
from ..automation.contracts import RecordId, AutomationRequest
from ..agent_studio.contracts import AgentRef

Id=Annotated[str,Field(pattern=r"^[0-9a-f]{32}$")]
Revision=Annotated[int,Field(strict=True,ge=1,le=24)]
Check=Literal["inputs","outputs","exceptions","constraints"]

class Create(Strict):
    event_id:RecordId
    description:str=Field(min_length=1,max_length=500)

class Ref(Strict):
    conversation_id:Id

class RevisionRef(Ref):
    expected_revision:Revision

class Turn(RevisionRef):
    event_id:RecordId
    action:Literal["append","replace","confirm","adopt"]
    message:str|None=Field(default=None,min_length=1,max_length=500)
    checkpoint:Check|None=None

    @model_validator(mode="after")
    def payload(self):
        if (self.message is not None)!=(self.action in ("append","replace")):
            raise ValueError("Text is required only for refinement.")
        if (self.checkpoint is not None)!=(self.action=="confirm"):
            raise ValueError("A checkpoint is required only for confirmation.")
        return self

class Compile(RevisionRef):
    automation:AutomationRequest
    agent_topic:str|None=Field(default=None,min_length=1,max_length=500)
    agent:AgentRef|None=None

class State(Strict):
    description:str=Field(min_length=1,max_length=500)
    intent:Intent
    source_job:Id|None=None
    confirmed:tuple[Check,...]=Field(default=(),max_length=4)
