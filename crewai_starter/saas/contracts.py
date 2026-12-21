"""Operator-owned plan and sanitized aggregate usage schemas."""
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field

Count = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    active: bool = Field(default=True, strict=True)
    monthly_fee_brl_cents: Count | None = None
    jobs_per_day: int = Field(strict=True, ge=0, le=1000)
    observed_tokens_per_job: int = Field(default=0, strict=True, ge=0, le=10_000_000)
    max_active_jobs: int = Field(strict=True, ge=0, le=1000)
    max_active_processes: int = Field(strict=True, ge=0, le=500)
    max_active_schedules: int = Field(strict=True, ge=0, le=200)
    trigger_runs_per_day: int = Field(strict=True, ge=0, le=5000)
    automation_records_per_day: Count
    max_pending_missions: int = Field(default=20, strict=True, ge=0, le=500)
    max_retained_missions: int = Field(default=100, strict=True, ge=0, le=500)
    max_retained_jobs: int = Field(default=250, strict=True, ge=0, le=1000)
    max_retained_processes: int = Field(default=100, strict=True, ge=0, le=500)
    max_retained_schedules: int = Field(default=50, strict=True, ge=0, le=200)
    max_retained_trigger_runs: int = Field(default=1000, strict=True, ge=0, le=5000)


class TenantPlan(BaseModel):
    tenant: str
    plan: Plan


class UsageReport(BaseModel):
    tenant: str
    day_utc: str
    month_utc: str
    plan: Plan
    jobs_submitted_today: int
    jobs_started_today: int
    active_jobs: int
    active_processes: int
    active_schedules: int
    pending_missions: int
    retained_missions: int
    retained_jobs: int
    retained_processes: int
    retained_schedules: int
    retained_trigger_runs: int
    trigger_runs_today: int
    automation_runs_today: int
    automation_records_today: int
    automation_runs_this_month: int
    automation_records_this_month: int
    jobs_started_this_month: int
    jobs_with_complete_tokens: int
    jobs_with_unknown_tokens: int
    observed_tokens_this_month: int
    jobs_with_cost_estimate: int
    estimated_known_cost_usd: float | None
