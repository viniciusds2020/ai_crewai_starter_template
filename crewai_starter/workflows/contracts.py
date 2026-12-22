"""The visual editor stores only the existing allowlisted step contracts."""
from typing import Annotated
from pydantic import Field, field_validator
from ..automation.contracts import Strict, RecordId
from ..processes.contracts import Step, ProcessId

Version = Annotated[int, Field(strict=True, ge=1, le=20)]


class Draft(Strict):
    title: str=Field(min_length=1,max_length=120)
    steps: tuple[Step,...]=Field(min_length=2,max_length=12)

    @field_validator("title")
    @classmethod
    def clean_title(cls,value):
        value=value.strip()
        if not value or any(ord(c)<32 for c in value):
            raise ValueError("Invalid title.")
        return value


class Create(Strict):
    event_id: RecordId
    draft: Draft


class Ref(Strict):
    workflow_id: ProcessId
    version: Version | None=None


class Update(Strict):
    workflow_id: ProcessId
    expected_version: Version
    draft: Draft


class Run(Strict):
    workflow_id: ProcessId
    version: Version
    event_id: RecordId
