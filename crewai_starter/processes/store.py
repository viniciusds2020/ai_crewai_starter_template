"""Process state and agent admission share the existing SQLite transaction."""
from contextlib import contextmanager
from uuid import uuid4
from ..governance.policy import assert_action, enabled, GovernanceError, screen_model
from ..platform import store as jobs
from ..saas import limits
from ..billing import service as billing
from .contracts import (ProcessSummary, ProcessStatus, StepEvent, AgentStep,
                        ApprovalStep, ProcessRequest)

MAX_PROCESSES = 500


class ProcessError(RuntimeError):
    def __init__(self,status,message):
        self.status=status
        super().__init__(message)


@contextmanager
def db():
    with jobs.db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS processes (
            id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, revision TEXT NOT NULL,
            event_id TEXT NOT NULL, request TEXT NOT NULL, status TEXT NOT NULL, step TEXT NOT NULL,
            job_id TEXT, created TEXT NOT NULL, updated TEXT NOT NULL, error TEXT,
            UNIQUE(tenant,principal,revision,event_id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS process_events (
            seq INTEGER PRIMARY KEY, process_id TEXT NOT NULL, payload TEXT NOT NULL)""")
        yield conn


def owner():
    access=assert_action("automation")
    return (access.tenant.id,access.principal.id,access.revision) if access else ("local","local","local")


def _get(conn,id,scope):
    row=conn.execute("SELECT * FROM processes WHERE id=? AND tenant=? AND principal=? AND revision=?",(id,*scope)).fetchone()
    if row is None:
        raise ProcessError(404,"Process not found.")
    return row


def _summary(row):
    return ProcessSummary(process_id=row["id"],status=row["status"],current_step=row["step"],
                          job_id=row["job_id"],created_at=row["created"],updated_at=row["updated"],error_code=row["error"])


def _events(conn,id):
    return tuple(StepEvent.model_validate_json(r[0]) for r in conn.execute(
        "SELECT payload FROM process_events WHERE process_id=? ORDER BY seq",(id,)))


def _status(conn,row):
    return ProcessStatus(**_summary(row).model_dump(),events=_events(conn,row["id"]))


def _event(conn,row,event,**kwargs):
    obj=StepEvent(step_id=row["step"],event=event,at=jobs.now(),**kwargs)
    conn.execute("INSERT INTO process_events(process_id,payload) VALUES(?,?)",(row["id"],obj.model_dump_json()))


def _update(conn,row,status,step=None,job_id=None,error=None):
    conn.execute("UPDATE processes SET status=?,step=?,job_id=?,updated=?,error=? WHERE id=?",
                 (status,step or row["step"],job_id,jobs.now(),error,row["id"]))


def prepare_submission(request,conn=None):
    scope=owner()
    access=assert_action("automation")
    for step in request.steps:
        if isinstance(step,AgentStep):
            if step.job.template in {'workflow_design','supervisor_review'}:
                raise GovernanceError(422,'Planning jobs cannot be process steps.')
            if access and ("generate" not in access.capabilities or not access.tenant.allow_model_processing):
                raise GovernanceError(403,"Agent processing not permitted.")
            screen_model(step.job.topic)
    if any(isinstance(s,AgentStep) and s.job.agent for s in request.steps):
        from ..agent_studio import service as studio
        if conn is None:
            with jobs.db() as db_conn:
                studio.check_process(db_conn,request,scope)
        else:
            studio.check_process(conn,request,scope)
    return scope


def insert_prepared(conn,request,scope):
    if owner()!=scope:
        raise GovernanceError(403,"Process authorization changed.")
    if any(isinstance(s,AgentStep) and s.job.agent for s in request.steps):
        from ..agent_studio import service as studio
        studio.check_process(conn,request,scope)
    payload=request.model_dump_json()
    row=conn.execute("SELECT * FROM processes WHERE tenant=? AND principal=? AND revision=? AND event_id=?",
                     (*scope,request.event_id)).fetchone()
    if row:
        if row["request"]!=payload:
            raise ProcessError(409,"Event ID already used with a different process.")
        return _status(conn,row)
    if conn.execute("SELECT count(*) FROM processes").fetchone()[0]>=MAX_PROCESSES:
        raise ProcessError(429,"Process capacity reached.")
    limits.process_admission(conn,scope[0])
    id=uuid4().hex
    stamp=jobs.now()
    if billing.metering_enabled(conn,stamp[:7]):
        billing.reserve(conn,scope[0],limits.plan_for_current(),stamp[:7],"process_runs")
    conn.execute("""INSERT INTO processes(id,tenant,principal,revision,event_id,request,status,step,created,updated)
                  VALUES(?,?,?,?,?,?,'queued',?,?,?)""",(id,*scope,request.event_id,payload,request.steps[0].id,stamp,stamp))
    return _status(conn,_get(conn,id,scope))


def submit(request):
    scope=prepare_submission(request)
    with db() as conn:
        return insert_prepared(conn,request,scope)

def status(id):
    scope=owner()
    with db() as conn:
        return _status(conn,_get(conn,id,scope))


def list_processes():
    scope=owner()
    with db() as conn:
        return [_summary(r) for r in conn.execute(
            "SELECT * FROM processes WHERE tenant=? AND principal=? AND revision=? ORDER BY created DESC,id LIMIT 100",scope)]


def decide(request):
    scope=owner()
    with db() as conn:
        row=_get(conn,request.process_id,scope)
        if row["status"]!="waiting_approval" or row["step"]!=request.step_id:
            raise ProcessError(409,"Process is not awaiting this approval.")
        step=step_for(row)
        if not isinstance(step,ApprovalStep):
            raise ProcessError(409,"Invalid approval state.")
        if request.decision=="approve":
            _event(conn,row,"approved",target=step.next)
            _update(conn,row,"queued",step.next)
        else:
            _event(conn,row,"rejected")
            _update(conn,row,"rejected")
        return _status(conn,_get(conn,row["id"],scope))


def cancel(id):
    scope=owner()
    with db() as conn:
        row=_get(conn,id,scope)
        if row["status"] not in ("queued","waiting_approval"):
            raise ProcessError(409,"Only queued or approval-waiting processes can be cancelled.")
        _event(conn,row,"cancelled")
        _update(conn,row,"cancelled")
        return _status(conn,_get(conn,id,scope))


def step_for(row):
    return next(s for s in ProcessRequest.model_validate_json(row["request"]).steps if s.id==row["step"])


def claim():
    """Only a trusted exclusive worker calls this. Agent waits do not busy-loop."""
    with db() as conn:
        row=conn.execute("""SELECT p.* FROM processes p LEFT JOIN jobs j ON j.id=p.job_id
                        WHERE p.status='queued' OR (p.status='waiting_agent' AND
                        (j.id IS NULL OR j.status IN ('approved','rejected','cancelled','failed')))
                        ORDER BY p.updated,p.id LIMIT 1""").fetchone()
        if row is None:
            return None
        _update(conn,row,"running",job_id=row["job_id"])
        return dict(row)


def running(conn,row):
    current=conn.execute("SELECT * FROM processes WHERE id=?",(row["id"],)).fetchone()
    if current is None or current["status"]!="running" or current["step"]!=row["step"]:
        raise ProcessError(409,"Unexpected process state.")
    return current


def transition(row,event,status,target=None,result=None,job_id=None,error=None):
    with db() as conn:
        current=running(conn,row)
        _event(conn,current,event,target=target,result=result,job_id=job_id or current["job_id"])
        _update(conn,current,status,target,job_id,error)


def result_for(row,source):
    with db() as conn:
        return next(e.result for e in _events(conn,row["id"]) if e.step_id==source and e.event=="automation")


def enqueue_agent(row,step):
    scope,route=jobs.prepare_submission(step.job)
    if scope!=(row["tenant"],row["principal"],row["revision"]):
        raise GovernanceError(403,"Process authorization changed.")
    with db() as conn:
        current=running(conn,row)
        job=jobs.insert_prepared(conn,step.job,scope,route)
        _event(conn,current,"agent_queued",job_id=job.job_id)
        _update(conn,current,"waiting_agent",job_id=job.job_id)


def agent_outcome(row):
    with db() as conn:
        current=running(conn,row)
        job=conn.execute("SELECT status FROM jobs WHERE id=? AND tenant=? AND principal=? AND revision=?",
                         (current["job_id"],row["tenant"],row["principal"],row["revision"])).fetchone()
        return job["status"] if job else "failed"


def recover():
    with db() as conn:
        for row in conn.execute("SELECT * FROM processes WHERE status='running'").fetchall():
            _event(conn,row,"failed",job_id=row["job_id"])
            _update(conn,row,"failed",job_id=row["job_id"],error="interrupted")
