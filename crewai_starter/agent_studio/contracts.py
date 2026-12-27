"""Typed configuration, no executable code, model credentials or tool selection."""
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, field_validator

ID=Annotated[str,Field(pattern=r"^[a-f0-9]{32}$")]
Event=Annotated[str,Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Version=Annotated[int,Field(strict=True,ge=1,le=20)]

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True,frozen=True)

class AgentSpec(Strict):
    title:str=Field(min_length=1,max_length=120)
    template:str=Field(min_length=1,max_length=64)
    role:str=Field(min_length=1,max_length=120)
    goal:str=Field(min_length=1,max_length=500)
    instructions:str=Field(min_length=1,max_length=1500)
    expected_output:str=Field(min_length=1,max_length=500)

    @field_validator("title","role","goal","instructions","expected_output")
    @classmethod
    def literal_text(cls,value):
        # CrewAI interpolates input placeholders in definitions. User text is
        # deliberately literal, not an interpolation template.
        if "{" in value or "}" in value or any(ord(c)<32 and c not in "\n\t" for c in value):
            raise ValueError("Use literal text without placeholders or control characters.")
        return value

class AgentRef(Strict):
    agent_id:ID
    version:Version

class Detail(Strict):
    agent_id:ID
    version:Version|None=None

class Create(Strict):
    event_id:Event
    spec:AgentSpec

class Update(Strict):
    agent_id:ID
    expected_version:Version
    spec:AgentSpec

class TestRun(AgentRef):
    event_id:Event
    topic:str=Field(min_length=1,max_length=500)
