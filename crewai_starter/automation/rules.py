"""Shared pure deterministic automation rules."""
from .contracts import AutomationRequest, AutomationResult, Decision, DocumentBatch, InvoiceBatch, LeadBatch, Reason, Outcome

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


def result_from_decisions(request, decisions):
    """Pure result shared by production and the isolated sandbox."""
    return AutomationResult(
        workflow=request.batch.workflow,
        status="review_required" if any(d.outcome!="ready" for d in decisions) else "completed",
        decisions=tuple(decisions), total=len(decisions),
        ready=sum(d.outcome=="ready" for d in decisions),
        review=sum(d.outcome=="review" for d in decisions),
        blocked=sum(d.outcome=="blocked" for d in decisions),
    )


