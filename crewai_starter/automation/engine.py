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


from .rules import _decisions, result_from_decisions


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
        self.state.result = result_from_decisions(self.state.request, self.state.decisions)
        return self.state.result

    @listen("all_ready")
    def complete(self):
        return self._finish(False)

    @listen("needs_review")
    def review(self):
        return self._finish(True)
