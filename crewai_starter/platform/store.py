"""Single-host SQLite queue. Operation-level transactions, owner and policy revision checks."""
import os
import json
import sqlite3
import stat
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from ..governance.policy import enabled, assert_action, screen_model
from ..settings import Settings
from ..saas import limits
from ..billing import service as billing
from .contracts import JobStatus,JobList,JobRequest,Draft,PlanningDraft,Decision,Usage,Review
from ..supervisor.contracts import SpecialistDraft

MAX_JOBS=1000
MAX_PAYLOAD=128_000


class JobError(RuntimeError):
    def __init__(self,status,message):
        self.status=status
        super().__init__(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def path():
    enabled()
    raw=os.getenv("STARTER_JOBS_DB","").strip()
    if not raw:
        raise JobError(503,"Job queue is not configured.")
    p=Path(raw).absolute()
    if p.is_symlink() or not p.parent.is_dir() or (p.exists() and not p.is_file()):
        raise JobError(503,"Job storage unavailable.")
    return p


@contextmanager
def db():
    p=path()
    try:
        try:
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
        except FileExistsError:
            pass
        if limits.on() and stat.S_IMODE(p.stat().st_mode)&0o077:
            raise JobError(503,"SaaS job storage must be private.")
        with sqlite3.connect(p,timeout=5,isolation_level=None) as conn:
            conn.row_factory=sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE IF NOT EXISTS platform_meta (id INTEGER PRIMARY KEY CHECK(id=1),mode TEXT NOT NULL)")
            mode=limits.mode()
            conn.execute("INSERT OR IGNORE INTO platform_meta VALUES(1,?)",(mode,))
            if conn.execute("SELECT mode FROM platform_meta WHERE id=1").fetchone()[0]!=mode:
                raise JobError(503,"Job database trust mode mismatch.")
            conn.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, revision TEXT NOT NULL,
                template TEXT NOT NULL, request TEXT NOT NULL, route TEXT NOT NULL, status TEXT NOT NULL,
                created TEXT NOT NULL, updated TEXT NOT NULL, started TEXT, draft TEXT, usage TEXT, error TEXT)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS events (
                job_id TEXT NOT NULL, status TEXT NOT NULL, at TEXT NOT NULL)""")
            yield conn
            conn.commit()
    except (sqlite3.Error,OSError):
        raise JobError(503,"Job storage unavailable.") from None
    finally:
        if "conn" in locals():
            conn.close()


def _owner():
    a=assert_action("generate")
    return (a.principal.tenant,a.principal.id,a.revision) if a else ("local","local","local")


def _event(conn,id,status):
    conn.execute("INSERT INTO events VALUES(?,?,?)",(id,status,now()))


def _status(row):
    return JobStatus(job_id=row["id"],template=row["template"],status=row["status"],
                     agent=json.loads(row["request"]).get("agent"),
                     model_route=row["route"],created_at=row["created"],updated_at=row["updated"],
                     error_code=row["error"],usage=Usage.model_validate_json(row["usage"]) if row["usage"] else None)


def _get(conn,id,owner):
    row=conn.execute("SELECT * FROM jobs WHERE id=? AND tenant=? AND principal=? AND revision=?",(id,*owner)).fetchone()
    if not row:
        raise JobError(404,"Job not found.")
    return row


def prepare_submission(request: JobRequest, *, allow_designer=False, allow_supervisor=False):
    """Validate authorization, data screening and model route before DB admission."""
    owner=_owner()
    if request.template=='workflow_design':
        if not allow_designer or request.agent:
            raise JobError(403,'Use the governed workflow designer endpoint.')
        from ..designer import service as designer
        designer.scope('generate')
    if request.template=='supervisor_review':
        if not allow_supervisor or request.agent:raise JobError(403,'Use the governed supervisor endpoint.')
        from ..supervisor import service as supervisor
        supervisor.scope('generate')
    screen_model(request.topic)
    return owner, Settings.from_env().admission_route


def insert_prepared(conn, request: JobRequest, owner, route, *, allow_agent_draft=False, allow_designer=False, allow_supervisor=False):
    """Internal atomic admission; caller must have prepared in generate context."""
    if _owner()!=owner:
        raise JobError(403,"Job authorization changed.")
    if request.template=='workflow_design':
        if not allow_designer or request.agent:
            raise JobError(403,'Use the governed workflow designer endpoint.')
        from ..designer import service as designer
        designer.scope('generate')
    if request.template=='supervisor_review':
        if not allow_supervisor or request.agent:raise JobError(403,'Use the governed supervisor endpoint.')
        from ..supervisor import service as supervisor
        supervisor.scope('generate')
    if request.agent:
        from ..agent_studio import service as studio
        studio.resolve(conn,request.agent,request.template,owner,allow_draft=allow_agent_draft)
    if conn.execute("SELECT count(*) FROM jobs").fetchone()[0]>=MAX_JOBS:
        raise JobError(429,"Queue capacity reached; rotate terminal jobs offline.")
    limits.job_admission(conn,owner[0])
    id=uuid4().hex
    timestamp=now()
    if billing.metering_enabled(conn,timestamp[:7]):
        billing.admission(conn,owner[0],limits.plan_for_current(),timestamp[:7])
    conn.execute("""INSERT INTO jobs(id,tenant,principal,revision,template,request,route,status,created,updated)
                    VALUES(?,?,?,?,?,?,?,'queued',?,?)""",(id,*owner,request.template,request.model_dump_json(),route,timestamp,timestamp))
    _event(conn,id,"queued")
    return _status(_get(conn,id,owner))


def submit(request: JobRequest):
    owner, route = prepare_submission(request)
    with db() as conn:
        return insert_prepared(conn,request,owner,route)


def list_jobs():
    owner=_owner()
    with db() as conn:
        rows=conn.execute("SELECT * FROM jobs WHERE tenant=? AND principal=? AND revision=? ORDER BY created DESC LIMIT 100",owner)
        return JobList(jobs=[_status(r) for r in rows])


def status(id):
    owner=_owner()
    with db() as conn:
        return _status(_get(conn,id,owner))


def draft(id,*,approved=False):
    owner=_owner()
    with db() as conn:
        row=_get(conn,id,owner)
        if row["status"] not in ({"approved"} if approved else {"review","approved"}) or not row["draft"]:
            raise JobError(409,"Result is not available in this state.")
        contract=PlanningDraft if row["template"]=="workflow_design" else SpecialistDraft if row["template"]=="supervisor_review" else Draft
        return contract.model_validate_json(row["draft"])


def decide(decision:Decision):
    owner=_owner()
    with db() as conn:
        row=_get(conn,decision.job_id,owner)
        if row["status"]!="review":
            raise JobError(409,"Job is not awaiting review.")
        state="approved" if decision.decision=="approve" else "rejected"
        conn.execute("UPDATE jobs SET status=?,updated=?,draft=CASE WHEN ?='rejected' THEN NULL ELSE draft END WHERE id=?",
                     (state,now(),state,decision.job_id))
        _event(conn,decision.job_id,state)
        return _status(_get(conn,decision.job_id,owner))


def cancel(id):
    owner=_owner()
    with db() as conn:
        row=_get(conn,id,owner)
        if row["status"]!="queued":
            raise JobError(409,"Only a queued job can be cancelled.")
        conn.execute("UPDATE jobs SET status='cancelled',updated=? WHERE id=?",(now(),id))
        _event(conn,id,"cancelled")
        return _status(_get(conn,id,owner))


def claim(daily_limit):
    """Trusted worker only, serialized by SQLite and a process-wide file lock."""
    with db() as conn:
        stamp=now()
        if conn.execute("SELECT count(*) FROM jobs WHERE started>=?",(stamp[:10],)).fetchone()[0]>=daily_limit:
            return None
        metering=billing.metering_enabled(conn,stamp[:7])
        if limits.on():
            plans,revision=limits.plans()
            row=None
            billable=False
            for candidate in conn.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created,id"):
                plan=plans.get(candidate["tenant"])
                # Revoked/old jobs still go through existing fail-closed worker authorization.
                if plan is None or not plan.active or candidate["revision"]!=revision:
                    row=candidate
                    billable=False
                    break
                if (limits.count(conn,"SELECT count(*) FROM jobs WHERE tenant=? AND started>=?",
                                 (candidate["tenant"],stamp[:10]))<plan.jobs_per_day
                    and billing.eligible(conn,candidate["tenant"],plan,stamp[:7])):
                    row=candidate
                    billable=True
                    break
        else:
            billable=False
            row=conn.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created,id LIMIT 1").fetchone()
        if not row:
            return None
        if billable and metering:
            billing.start_job(conn,row,plan,stamp[:7])
        conn.execute("UPDATE jobs SET status='running',started=?,updated=? WHERE id=?",(stamp,stamp,row["id"]))
        _event(conn,row["id"],"running")
        return {**dict(row),"started":stamp,"billing_ineligible":metering and not billable}


def finish(id,result:Draft|PlanningDraft|SpecialistDraft|None,usage:Usage,error=None):
    payload=result.model_dump_json() if result else None
    if payload and len(payload.encode())>MAX_PAYLOAD:
        payload,error=None,"output_limit"
    state="review" if payload and not error else "failed"
    with db() as conn:
        result=conn.execute("UPDATE jobs SET status=?,updated=?,draft=?,usage=?,error=? WHERE id=? AND status='running'",
                            (state,now(),payload if state=="review" else None,usage.model_dump_json(),error,id))
        if result.rowcount!=1:
            raise JobError(409,"Unexpected worker state.")
        billing.complete_job(conn,id,usage)
        _event(conn,id,state)


def recover():
    """Only under the exclusive worker lock; never replay uncertain paid runs."""
    with db() as conn:
        ids=[r[0] for r in conn.execute("SELECT id FROM jobs WHERE status='running'")]
        for id in ids:
            billing.complete_job(conn,id)
            conn.execute("UPDATE jobs SET status='failed',error='interrupted',updated=? WHERE id=?",(now(),id))
            _event(conn,id,"failed")
        return len(ids)
