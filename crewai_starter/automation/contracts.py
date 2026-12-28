"""Strict, bounded contracts; no arbitrary code, tools, paths or URLs."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from ..platform.contracts import JobRequest, JobStatus

RecordId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Cents = Annotated[int, Field(strict=True, ge=0, le=10**12)]
Workflow = Literal["document_intake", "invoice_reconciliation", "lead_triage"]
Outcome = Literal["ready", "review", "blocked"]
Reason = Literal["validated", "missing_metadata", "unknown_category", "matched",
                 "amount_mismatch", "consent_missing", "qualified", "qualification_pending"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Document(Strict):
    record_id: RecordId
    category: Literal["legal", "technical", "invoice", "other", "unknown"]
    metadata_complete: bool = Field(strict=True)


class Invoice(Strict):
    record_id: RecordId
    expected_cents: Cents
    received_cents: Cents


class Lead(Strict):
    record_id: RecordId
    consent_to_contact: bool = Field(strict=True)
    qualified: bool = Field(strict=True)


class DocumentBatch(Strict):
    workflow: Literal["document_intake"]
    records: tuple[Document, ...] = Field(min_length=1, max_length=100)


class InvoiceBatch(Strict):
    workflow: Literal["invoice_reconciliation"]
    records: tuple[Invoice, ...] = Field(min_length=1, max_length=100)
    tolerance_cents: Cents = 0


class LeadBatch(Strict):
    workflow: Literal["lead_triage"]
    records: tuple[Lead, ...] = Field(min_length=1, max_length=100)


Batch = Annotated[DocumentBatch | InvoiceBatch | LeadBatch, Field(discriminator="workflow")]


class AutomationRequest(Strict):
    batch: Batch

    @model_validator(mode="after")
    def unique_ids(self):
        ids = [r.record_id for r in self.batch.records]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate record ID.")
        return self


class Decision(Strict):
    record_id: RecordId
    outcome: Outcome
    reason: Reason


class AutomationResult(Strict):
    workflow: Workflow
    status: Literal["completed", "review_required"]
    decisions: tuple[Decision, ...]
    total: int
    ready: int
    review: int
    blocked: int
    llm_calls: Literal[0] = 0


class HybridRequest(Strict):
    automation: AutomationRequest
    # Explicit, caller-authored topic. Never populated from record IDs or values.
    review_job: JobRequest

    @model_validator(mode='after')
    def advisory_job(self):
        if self.review_job.template in {'workflow_design','supervisor_review'}:raise ValueError('Planning jobs cannot be used as advisory jobs.')
        return self


class HybridResult(Strict):
    automation: AutomationResult
    job: JobStatus | None = None
