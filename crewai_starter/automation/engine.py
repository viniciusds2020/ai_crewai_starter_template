"""Native CrewAI Flow with deterministic rules and explicit exception routing."""
import os

from pydantic import BaseModel, Field
from .contracts import (
    AutomationRequest, AutomationResult, Decision, DocumentBatch, InvoiceBatch,
    LeadBatch, Reason, Outcome,
)

os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
from crewai.flow.flow import Flow, start, router, listen


class AutomationState(BaseModel):
    request: AutomationRequest
    decisions: list[Decision] = Field(default_factory=list)
    result: AutomationResult | None = None


def _decisions(request: AutomationRequest) -> list[Decision]:
    batch = request.batch
    decisions = []
    for record in batch.records:
        outcome: Outcome
        reason: Reason
        if isinstance(batch, DocumentBatch):
            if not record.metadata_complete:
                outcome, reason = "review", "missing_metadata"
            elif record.category == "unknown":
                outcome, reason = "review", "unknown_category"
            else:
                outcome, reason = "ready", "validated"
        elif isinstance(batch, InvoiceBatch):
            if abs(record.expected_cents - record.received_cents) <= batch.tolerance_cents:
                outcome, reason = "ready", "matched"
            else:
                outcome, reason = "review", "amount_mismatch"
        elif isinstance(batch, LeadBatch):
            if not record.consent_to_contact:
                outcome, reason = "blocked", "consent_missing"
            elif record.qualified:
                outcome, reason = "ready", "qualified"
            else:
                outcome, reason = "review", "qualification_pending"
        else:
            raise ValueError("Unsupported workflow.")
        decisions.append(Decision(record_id=record.record_id, outcome=outcome, reason=reason))
    return decisions


class AutomationFlow(Flow[AutomationState]):
    @start()
    def evaluate(self):
        self.state.result = None
        self.state.decisions = _decisions(self.state.request)

    @router(evaluate)
    def route(self):
        if any(d.outcome != "ready" for d in self.state.decisions):
            return "needs_review"
        return "all_ready"

    def _finish(self, review_required: bool):
        decisions = self.state.decisions
        self.state.result = AutomationResult(
            workflow=self.state.request.batch.workflow,
            status="review_required" if review_required else "completed",
            decisions=tuple(decisions), total=len(decisions),
            ready=sum(d.outcome == "ready" for d in decisions),
            review=sum(d.outcome == "review" for d in decisions),
            blocked=sum(d.outcome == "blocked" for d in decisions),
        )
        return self.state.result

    @listen("all_ready")
    def complete(self):
        return self._finish(False)

    @listen("needs_review")
    def review(self):
        return self._finish(True)
