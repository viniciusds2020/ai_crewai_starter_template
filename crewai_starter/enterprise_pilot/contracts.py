"""Strict operator attestations; references are not verified evidence."""
from typing import Annotated,Literal
from pydantic import BaseModel,ConfigDict,Field

ID=Annotated[str,Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Digest=Annotated[str,Field(pattern=r"^[a-f0-9]{64}$")]

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True,frozen=True)

class Attestations(Strict):
    contract_reviewed: bool
    data_access_reviewed: bool
    backup_restore_exercised: bool
    live_provider_tested: bool
    cost_budget_reviewed: bool
    support_owner_assigned: bool
    availability_objectives_defined: bool
    rollback_exercised: bool

class Create(Strict):
    event_id: ID
    workflow_id: ID
    version: int=Field(ge=1,le=20)
    case_id: ID
    evidence_ref: ID
    attestations: Attestations
    max_runs: int=Field(ge=1,le=25)
    days: int=Field(ge=1,le=30)

class Ref(Strict):
    candidate_id: ID

class Decision(Ref):
    digest: Digest
    decision: Literal["authorize","reject","revoke"]
