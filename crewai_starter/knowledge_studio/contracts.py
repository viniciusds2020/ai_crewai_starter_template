"""Strict studio inputs; clients never submit filesystem paths or endpoints."""
from typing import Annotated,Literal
from pydantic import BaseModel,ConfigDict,Field
from ..governance.knowledge_service import KnowledgeRequest

Resource=Annotated[str,Field(min_length=1,max_length=255)]
Version=Annotated[int,Field(ge=1,le=20,strict=True)]
Cursor=Annotated[int,Field(ge=0,le=8192,strict=True)]

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True,str_strip_whitespace=False)

class Inspect(Strict):
    resource:Resource
    offset:Cursor=0
    limit:int=Field(default=10,ge=1,le=20,strict=True)
    view:Literal["parents","children"]="parents"

class Stage(Strict):
    resource:Resource
    expected_version:int=Field(ge=0,le=20,strict=True)
    text:str=Field(min_length=1,max_length=512*1024)

class VersionInspect(Inspect):
    version:Version

class Publish(Strict):
    resource:Resource
    version:Version
    expected_published:Version|None

class Withdraw(Strict):
    resource:Resource
    expected_published:Version

class Evaluate(KnowledgeRequest):
    expected_documents:list[Resource]=Field(default_factory=list,max_length=10)
