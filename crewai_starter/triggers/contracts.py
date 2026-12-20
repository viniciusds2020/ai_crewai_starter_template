"""Bounded trigger contracts. No URLs, filesystem paths or arbitrary callbacks."""
from datetime import datetime, timezone
import re
from typing import Literal, Annotated
from pydantic import Field, field_validator, model_validator
from ..automation.contracts import Strict, RecordId, Workflow, AutomationRequest, AutomationResult, Cents

TriggerId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class ScheduleRequest(Strict):
    automation: AutomationRequest
    first_run_at: datetime
    interval_seconds: Annotated[int, Field(strict=True, ge=60, le=2592000)] | None = None
    max_runs: int = Field(default=1, strict=True, ge=1, le=100)

    @field_validator("first_run_at", mode="before")
    @classmethod
    def require_timestamp(cls, value):
        if not isinstance(value, datetime) and (not isinstance(value, str) or
                not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", value)):
            raise ValueError("ISO 8601 timestamp required.")
        return value

    @field_validator("first_run_at")
    @classmethod
    def utc(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Explicit timezone required.")
        try:
            return value.astimezone(timezone.utc)
        except (OverflowError, ValueError):
            raise ValueError("Timestamp outside supported range.") from None

    @model_validator(mode="after")
    def recurring(self):
        if self.max_runs > 1 and self.interval_seconds is None:
            raise ValueError("Recurring schedule requires an interval.")
        return self


class WebhookRequest(Strict):
    event_id: RecordId
    automation: AutomationRequest


class CSVRequest(Strict):
    event_id: RecordId
    workflow: Workflow
    csv: str = Field(min_length=1, max_length=65536)
    tolerance_cents: Cents = 0


class ScheduleRef(Strict):
    schedule_id: TriggerId


class RunRef(Strict):
    run_id: TriggerId


class ScheduleStatus(Strict):
    schedule_id: TriggerId
    status: Literal["active", "completed", "cancelled"]
    next_run_at: datetime | None
    dispatched: int
    max_runs: int
    interval_seconds: int | None


class RunStatus(Strict):
    run_id: TriggerId
    source: Literal["schedule", "webhook", "csv"]
    schedule_id: TriggerId | None
    status: Literal["queued", "running", "completed", "failed"]
    created_at: datetime
    error_code: str | None
    result: AutomationResult | None
