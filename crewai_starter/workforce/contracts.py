"""Typed missions; no arbitrary instructions for the coordinator, callbacks or tools."""
from typing import Annotated, Literal
from pydantic import Field, model_validator
from ..automation.contracts import Strict, RecordId, AutomationRequest, Workflow
from .catalog import Specialty, AdvisoryType

MissionId=Annotated[str,Field(pattern=r"^[0-9a-f]{32}$")]
MissionPhase=Literal["pending_approval","rejected","in_progress","awaiting_review","completed","attention_required"]
TaskPhase=Literal["planned","not_dispatched","queued","running","awaiting_review","completed","attention_required"]


class AdvisoryTask(Strict):
    kind: Literal["advisory"]
    id: RecordId
    work_type: AdvisoryType
    topic: str=Field(min_length=1,max_length=500)

    @model_validator(mode="after")
    def topic_text(self):
        if not self.topic.strip():
            raise ValueError("Empty topic.")
        return self


class AutomationTask(Strict):
    kind: Literal["automation"]
    id: RecordId
    automation: AutomationRequest


Task=Annotated[AdvisoryTask|AutomationTask,Field(discriminator="kind")]


class MissionRequest(Strict):
    event_id: RecordId
    title: str=Field(min_length=1,max_length=120)
    tasks: tuple[Task,...]=Field(min_length=1,max_length=6)

    @model_validator(mode="after")
    def validate_mission(self):
        if not self.title.strip() or len({t.id for t in self.tasks})!=len(self.tasks):
            raise ValueError("Invalid title or duplicate task IDs.")
        if len(self.model_dump_json().encode("utf-8"))>128_000:
            raise ValueError("Mission exceeds input limit.")
        return self


class MissionRef(Strict):
    mission_id: MissionId


class MissionDecision(MissionRef):
    decision: Literal["approve","reject"]


class Specialist(Strict):
    role: Specialty
    name: str
    objective: str
    advisory_types: tuple[AdvisoryType,...]
    automation_types: tuple[Workflow,...]


class Catalog(Strict):
    coordinator: Literal["Jarvis"]="Jarvis"
    specialists: tuple[Specialist,...]


class TaskStatus(Strict):
    task_id: RecordId
    kind: Literal["automation","advisory"]
    specialist: Specialty
    status: TaskPhase
    work_type: AdvisoryType | None=None
    topic: str | None=None
    workflow: Workflow | None=None
    record_count: int | None=None
    automation: AutomationRequest | None=None
    child_id: MissionId | None=None
    child_status: str | None=None
    ready: int | None=None
    review: int | None=None
    blocked: int | None=None


class MissionSummary(MissionRef):
    title: str
    status: MissionPhase
    task_count: int
    completed: int
    attention_required: int
    awaiting_review: int
    created_at: str
    approved_at: str | None=None


class MissionStatus(MissionSummary):
    tasks: tuple[TaskStatus,...]


class MissionList(Strict):
    missions: tuple[MissionSummary,...]
