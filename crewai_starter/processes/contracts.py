"""Forward-only validated process graphs; no scripts, URLs or arbitrary tool calls."""
from typing import Annotated, Literal
from pydantic import Field, model_validator
from ..automation.contracts import Strict, RecordId, AutomationRequest, AutomationResult
from ..platform.contracts import JobRequest

ProcessId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Phase = Literal["queued", "running", "waiting_approval", "waiting_agent",
                "completed", "rejected", "failed", "cancelled"]


class AutomationStep(Strict):
    kind: Literal["automation"]
    id: RecordId
    automation: AutomationRequest
    next: RecordId


class BranchStep(Strict):
    kind: Literal["branch"]
    id: RecordId
    source: RecordId
    predicate: Literal["all_ready", "has_review", "has_blocked"]
    if_true: RecordId
    if_false: RecordId


class ApprovalStep(Strict):
    kind: Literal["approval"]
    id: RecordId
    next: RecordId


class AgentStep(Strict):
    kind: Literal["agent"]
    id: RecordId
    job: JobRequest
    next: RecordId


class EndStep(Strict):
    kind: Literal["end"]
    id: RecordId


Step = Annotated[AutomationStep | BranchStep | ApprovalStep | AgentStep | EndStep,
                 Field(discriminator="kind")]


def branch_matches(predicate, result):
    return {"all_ready":result.ready==result.total,
            "has_review":result.review>0,"has_blocked":result.blocked>0}[predicate]


def successors(step):
    if isinstance(step, EndStep):
        return ()
    if isinstance(step, BranchStep):
        return (step.if_true, step.if_false)
    return (step.next,)


class ProcessRequest(Strict):
    event_id: RecordId
    steps: tuple[Step, ...] = Field(min_length=2, max_length=12)

    @model_validator(mode="after")
    def graph(self):
        ids = {s.id: i for i, s in enumerate(self.steps)}
        if len(ids) != len(self.steps):
            raise ValueError("Duplicate step ID.")
        if not isinstance(self.steps[0], AutomationStep):
            raise ValueError("First step must be an automation.")
        if sum(isinstance(s, AgentStep) for s in self.steps) > 2:
            raise ValueError("At most two agent steps.")
        # Intersection of previously executed automation IDs over every incoming
        # path: a branch may only inspect a result guaranteed to exist.
        incoming = {self.steps[0].id: set()}
        for i, step in enumerate(self.steps):
            if step.id not in incoming:
                raise ValueError("Unreachable step.")
            guaranteed = incoming[step.id].copy()
            if isinstance(step, BranchStep) and step.source not in guaranteed:
                raise ValueError("Branch source not guaranteed on all paths.")
            if isinstance(step, AutomationStep):
                guaranteed.add(step.id)
            for target in successors(step):
                if target not in ids or ids[target] <= i:
                    raise ValueError("Only forward edges to existing steps are allowed.")
                if target in incoming:
                    incoming[target].intersection_update(guaranteed)
                else:
                    incoming[target] = guaranteed.copy()
        if len(self.model_dump_json().encode("utf-8")) > 128_000:
            raise ValueError("Process payload too large.")
        return self


class ProcessRef(Strict):
    process_id: ProcessId


class ProcessDecision(ProcessRef):
    step_id: RecordId
    decision: Literal["approve", "reject"]


class StepEvent(Strict):
    step_id: RecordId
    event: Literal["automation", "branch", "approval_requested", "approved",
                   "rejected", "agent_queued", "agent_approved", "completed", "failed", "cancelled"]
    at: str
    result: AutomationResult | None = None
    target: RecordId | None = None
    job_id: ProcessId | None = None


class ProcessSummary(ProcessRef):
    status: Phase
    current_step: RecordId
    job_id: ProcessId | None
    created_at: str
    updated_at: str
    error_code: str | None


class ProcessStatus(ProcessSummary):
    events: tuple[StepEvent, ...]
