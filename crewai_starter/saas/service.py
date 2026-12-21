"""Tenant-admin-only aggregate reports across principals and policy revisions."""
from ..governance.policy import assert_action, GovernanceError
from ..platform import store as jobs
from ..platform.contracts import Usage
from ..triggers import store as triggers
from . import limits
from .contracts import TenantPlan, UsageReport


def plan():
    access=assert_action("saas_usage")
    selected=limits.plan_for_current()
    if not selected or access is None:
        raise GovernanceError(503,"SaaS reporting is not configured.")
    return TenantPlan(tenant=access.tenant.id,plan=selected)


def usage():
    selected=plan()
    tenant=selected.tenant
    day=limits.day()
    month=day[:7]
    start=month+"-01"
    with jobs.db() as conn:
        limits.init_meter(conn)
        def scalar(sql,*params):
            return limits.count(conn,sql,(tenant,*params))
        submitted=scalar("SELECT count(*) FROM jobs WHERE tenant=? AND created>=?",day)
        started=scalar("SELECT count(*) FROM jobs WHERE tenant=? AND started>=?",day)
        active_jobs=scalar("SELECT count(*) FROM jobs WHERE tenant=? AND status IN ('queued','running','review')")
        retained_jobs=scalar("SELECT count(*) FROM jobs WHERE tenant=?")
        retained_processes=processes=0
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='processes'").fetchone():
            retained_processes=scalar("SELECT count(*) FROM processes WHERE tenant=?")
            processes=scalar("SELECT count(*) FROM processes WHERE tenant=? AND status IN ('queued','running','waiting_approval','waiting_agent')")
        pending_missions=retained_missions=0
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workforce_missions'").fetchone():
            pending_missions=scalar("SELECT count(*) FROM workforce_missions WHERE tenant=? AND status='pending_approval'")
            retained_missions=scalar("SELECT count(*) FROM workforce_missions WHERE tenant=?")
        daily=conn.execute("SELECT runs,records FROM saas_automation_daily WHERE tenant=? AND day=?",(tenant,day)).fetchone()
        monthly=conn.execute("SELECT coalesce(sum(runs),0),coalesce(sum(records),0) FROM saas_automation_daily WHERE tenant=? AND day>=?",(tenant,start)).fetchone()
        total=known=unknown=cost_jobs=0
        cost=0.0
        for row in conn.execute("SELECT usage FROM jobs WHERE tenant=? AND started>=?",(tenant,start)):
            u=Usage.model_validate_json(row[0]) if row[0] else None
            if u is not None and u.total_tokens is not None and u.reports>0 and not u.incomplete:
                known+=1
                total+=u.total_tokens
                if u.estimated_cost_usd is not None:
                    cost_jobs+=1
                    cost+=u.estimated_cost_usd
            else:
                unknown+=1
    with triggers.db() as conn:
        schedules=limits.count(conn,"SELECT count(*) FROM schedules WHERE tenant=? AND status='active'",(tenant,))
        retained_schedules=limits.count(conn,"SELECT count(*) FROM schedules WHERE tenant=?",(tenant,))
        retained_trigger_runs=limits.count(conn,"SELECT count(*) FROM runs WHERE tenant=?",(tenant,))
        trigger_runs=limits.count(conn,"SELECT count(*) FROM runs WHERE tenant=? AND created>=?",(tenant,day))
    return UsageReport(tenant=tenant,plan=selected.plan,day_utc=day,month_utc=month,
        jobs_submitted_today=submitted,jobs_started_today=started,active_jobs=active_jobs,
        active_processes=processes,active_schedules=schedules,trigger_runs_today=trigger_runs,
        retained_jobs=retained_jobs,retained_processes=retained_processes,retained_schedules=retained_schedules,
        pending_missions=pending_missions,retained_missions=retained_missions,
        retained_trigger_runs=retained_trigger_runs,
        automation_runs_today=daily[0] if daily else 0,automation_records_today=daily[1] if daily else 0,
        automation_runs_this_month=monthly[0],automation_records_this_month=monthly[1],
        jobs_started_this_month=known+unknown,jobs_with_complete_tokens=known,jobs_with_unknown_tokens=unknown,
        observed_tokens_this_month=total,jobs_with_cost_estimate=cost_jobs,
        estimated_known_cost_usd=cost if cost_jobs else None)
