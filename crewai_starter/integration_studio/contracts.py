"""Only flat, explicitly bound fields; no URL, headers, expressions or secrets."""
from typing import Annotated, Literal
from pydantic import Field, model_validator
from ..integrations.contracts import Strict, ID, Kind

MappingId=Annotated[str,Field(pattern=r"^[a-f0-9]{32}$")]
Version=Annotated[int,Field(strict=True,ge=1,le=20)]
Input=Annotated[str,Field(strict=True,min_length=1,max_length=4000)]
FIELDS={
    "gmail_draft":("subject","body"),
    "outlook_draft":("subject","body"),
    "teams_message":("body",),
    "slack_webhook":("body",),
    "hubspot_task":("subject","body","due_at"),
    "odoo_order_count":("state",),
}

class Mapping(Strict):
    title:str=Field(min_length=1,max_length=120,pattern=r"^[^\x00-\x1f\x7f]+$")
    destination:ID
    kind:Kind
    fields:dict[Literal["subject","body","due_at","state"],ID]=Field(min_length=1,max_length=3)

    @model_validator(mode="after")
    def exact_fields(self):
        if set(self.fields)!=set(FIELDS[self.kind]) or len(set(self.fields.values()))!=len(self.fields):
            raise ValueError("Mapping must bind each required field to a distinct input.")
        return self

class Create(Strict):
    event_id:ID
    mapping:Mapping

class Ref(Strict):
    mapping_id:MappingId

class RevisionRef(Ref):
    version:Version

class Update(Ref):
    expected_version:Version
    event_id:ID
    mapping:Mapping

class DryRun(RevisionRef):
    event_id:ID
    inputs:dict[ID,Input]=Field(min_length=1,max_length=3)

class Submit(Strict):
    dry_run_id:MappingId
    inputs:dict[ID,Input]=Field(min_length=1,max_length=3)
