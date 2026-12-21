"""Tenant-scoped admission checks executed within existing store transactions."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from ..governance.policy import enabled, saas_enabled, current, read_policy, GovernanceError


class QuotaError(GovernanceError):
    def __init__(self):
        super().__init__(429,"Tenant plan quota reached.")


def on():
    enabled()  # ENV resolution and fail closed in local mode
    return saas_enabled()


def mode():
    return "saas" if on() else ("enforced" if enabled() else "local")


def plan_for_current():
    if not on():
        return None
    access=current()
    if access is None or access.tenant.plan is None or not access.tenant.plan.active:
        raise GovernanceError(403,"Tenant plan unavailable.")
    return access.tenant.plan


def plans():
    if not on():
        return {}, None
    policy,revision=read_policy()
    return {tenant.id:tenant.plan for tenant in policy.tenants},revision


def day():
    return datetime.now(timezone.utc).date().isoformat()


def count(conn,sql,params):
    return conn.execute(sql,params).fetchone()[0]


def check(value,limit):
    if value>=limit:
        raise QuotaError()


def job_admission(conn,tenant):
    plan=plan_for_current()
    if plan is not None:
        check(count(conn,"SELECT count(*) FROM jobs WHERE tenant=?",(tenant,)),plan.max_retained_jobs)
        check(count(conn,"SELECT count(*) FROM jobs WHERE tenant=? AND created>=?",(tenant,day())),plan.jobs_per_day)
        check(count(conn,"SELECT count(*) FROM jobs WHERE tenant=? AND status IN ('queued','running','review')",(tenant,)),plan.max_active_jobs)


def mission_admission(conn,tenant):
    plan=plan_for_current()
    if plan is not None:
        check(count(conn,"SELECT count(*) FROM workforce_missions WHERE tenant=?",(tenant,)),plan.max_retained_missions)
        check(count(conn,"SELECT count(*) FROM workforce_missions WHERE tenant=? AND status='pending_approval'",(tenant,)),plan.max_pending_missions)


def process_admission(conn,tenant):
    plan=plan_for_current()
    if plan is not None:
        check(count(conn,"SELECT count(*) FROM processes WHERE tenant=?",(tenant,)),plan.max_retained_processes)
        check(count(conn,"SELECT count(*) FROM processes WHERE tenant=? AND status IN ('queued','running','waiting_approval','waiting_agent')",(tenant,)),plan.max_active_processes)


def schedule_admission(conn,tenant):
    plan=plan_for_current()
    if plan is not None:
        check(count(conn,"SELECT count(*) FROM schedules WHERE tenant=?",(tenant,)),plan.max_retained_schedules)
        check(count(conn,"SELECT count(*) FROM schedules WHERE tenant=? AND status='active'",(tenant,)),plan.max_active_schedules)


def trigger_admission(conn,tenant,plan=None,stamp=None):
    if plan is None:
        plan=plan_for_current()
    if plan is not None:
        check(count(conn,"SELECT count(*) FROM runs WHERE tenant=?",(tenant,)),plan.max_retained_trigger_runs)
        check(count(conn,"SELECT count(*) FROM runs WHERE tenant=? AND created>=?",(tenant,stamp or day())),plan.trigger_runs_per_day)


def effective_token_limit(global_limit):
    plan=plan_for_current()
    if plan is None or not plan.observed_tokens_per_job:
        return global_limit
    return min(global_limit,plan.observed_tokens_per_job) if global_limit else plan.observed_tokens_per_job


def init_meter(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS saas_automation_daily (
        tenant TEXT NOT NULL, day TEXT NOT NULL, runs INTEGER NOT NULL, records INTEGER NOT NULL,
        PRIMARY KEY(tenant,day))""")


def reserve_automation(records):
    """Count attempted executions, including failures after reservation. No payload retained."""
    plan=plan_for_current()
    if plan is None:
        from ..billing import service as billing
        billing.active()
        return
    tenant=current().tenant.id
    from ..platform import store
    with store.db() as conn:
        init_meter(conn)
        stamp=day()
        row=conn.execute("SELECT records FROM saas_automation_daily WHERE tenant=? AND day=?",(tenant,stamp)).fetchone()
        if row is None and count(conn,"SELECT count(*) FROM saas_automation_daily",())>=20_000:
            raise GovernanceError(503,"SaaS automation meter capacity reached.")
        if (row[0] if row else 0)+records>plan.automation_records_per_day:
            raise QuotaError()
        from ..billing import service as billing
        billing.reserve(conn,tenant,plan,stamp[:7],"automation_records",records,automation_run=True)
        conn.execute("""INSERT INTO saas_automation_daily VALUES(?,?,1,?)
                     ON CONFLICT(tenant,day) DO UPDATE SET runs=runs+1,records=records+excluded.records""",
                     (tenant,stamp,records))


_worker_model=ContextVar("saas_worker_model",default=False)


@contextmanager
def worker_model_scope():
    """Trusted in-process worker context; never a caller-controlled parameter."""
    token=_worker_model.set(True)
    try:
        yield
    finally:
        _worker_model.reset(token)


def require_metered_model():
    if on() and not _worker_model.get():
        raise GovernanceError(403,"SaaS model generation must use the governed job queue.")
