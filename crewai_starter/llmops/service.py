"""Tenant-admin cost visibility; no model prompts, routes or customer payloads."""
from ..governance.policy import assert_action, GovernanceError
from ..saas.limits import plan_for_current, day
from ..platform import store
from ..settings import Settings
from .budget import profile_for, costs


def usage():
    a=assert_action("saas_usage")
    if a is None or plan_for_current() is None:
        raise GovernanceError(503,"SaaS reporting unavailable.")
    profile=profile_for(Settings.from_env())
    if profile is None:
        raise GovernanceError(503,"LLMOps cost controls unavailable.")
    today=day()
    with store.db() as conn:
        result=costs(conn,today,tenant=a.tenant.id)
    return {"tenant":a.tenant.id,"day_utc":today,**result,
            "tenant_daily_budget_micro_usd":profile.max_tenant_day_micro_usd,
            "tenant_known_remaining_micro_usd":(max(0,profile.max_tenant_day_micro_usd-result["known_micro_usd"]) if not result["unknown_jobs"] else None),
            "estimate_complete":result["unknown_jobs"]==0}
