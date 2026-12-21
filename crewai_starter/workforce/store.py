"""Jarvis mission board and all-or-nothing delegation in the existing SQLite store."""
from contextlib import contextmanager
from uuid import uuid4
from ..governance.policy import assert_action, within_action, screen_model, enabled, read_policy, GovernanceError
from ..platform import store as jobs
from ..platform.contracts import JobRequest
from ..processes import store as processes
from ..processes.contracts import ProcessRequest
from ..saas import limits
from .catalog import SPECIALISTS, ADVISORY, AUTOMATIONS
from .contracts import (Catalog, Specialist, AdvisoryTask, MissionRequest, MissionSummary,
                        MissionStatus, MissionList, TaskStatus)

MAX_MISSIONS=500


class MissionError(RuntimeError):
    def __init__(self,status,message):
        self.status=status
        super().__init__(message)


def catalog():
    assert_action("automation")
    return Catalog(specialists=tuple(Specialist(role=role,name=name,objective=goal,
        advisory_types=tuple(k for k,v in ADVISORY.items() if v==role),
        automation_types=tuple(k for k,v in AUTOMATIONS.items() if v==role))
        for role,(name,goal) in SPECIALISTS.items()))


@contextmanager
def db():
    with processes.db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS workforce_missions (
            id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, revision TEXT NOT NULL,
            event_id TEXT NOT NULL, request TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL,
            approved TEXT, UNIQUE(tenant,principal,revision,event_id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS workforce_children (
            mission_id TEXT NOT NULL, task_id TEXT NOT NULL, child_id TEXT NOT NULL,
            PRIMARY KEY(mission_id,task_id))""")
        yield conn


def _get(conn,id,scope):
    row=conn.execute("SELECT * FROM workforce_missions WHERE id=? AND tenant=? AND principal=? AND revision=?",(id,*scope)).fetchone()
    if row is None:
        raise MissionError(404,"Mission not found.")
    return row


def _scope(row):
    return row["tenant"],row["principal"],row["revision"]


def _task(conn,row,task,children):
    # Identity and original revision are checked even on child joins.
    id=children.get(task.id)
    status="planned" if row["status"]=="pending_approval" else "not_dispatched"
    kwargs={}
    if isinstance(task,AdvisoryTask):
        specialist=ADVISORY[task.work_type]
        kwargs.update(work_type=task.work_type,topic=task.topic)
        table="jobs"
    else:
        specialist=AUTOMATIONS[task.automation.batch.workflow]
        kwargs.update(workflow=task.automation.batch.workflow,record_count=len(task.automation.batch.records),automation=task.automation)
        table="processes"
    child_status=None
    if row["status"]=="dispatched":
        child=conn.execute(f"SELECT status FROM {table} WHERE id=? AND tenant=? AND principal=? AND revision=?",(id,*_scope(row))).fetchone()
        child_status=child["status"] if child else "missing"
        if child_status=="queued":
            status="queued"
        elif child_status in ("running","waiting_agent"):
            status="running"
        elif child_status in ("review","waiting_approval"):
            status="awaiting_review"
        elif child_status in ("approved","completed"):
            status="completed"
        else:
            status="attention_required"
        if child and table=="processes":
            result=next((e.result for e in processes._events(conn,id) if e.event=="automation"),None)
            if result is not None:
                kwargs.update(ready=result.ready, review=result.review, blocked=result.blocked)
                if status=="completed" and (result.review or result.blocked):
                    status="attention_required"
    return TaskStatus(task_id=task.id,kind=task.kind,specialist=specialist,status=status,
                      child_id=id,child_status=child_status,**kwargs)


def _status(conn,row):
    request=MissionRequest.model_validate_json(row["request"])
    children={r["task_id"]:r["child_id"] for r in conn.execute(
        "SELECT task_id,child_id FROM workforce_children WHERE mission_id=?",(row["id"],))}
    tasks=tuple(_task(conn,row,t,children) for t in request.tasks)
    completed=sum(t.status=="completed" for t in tasks)
    attention=sum(t.status=="attention_required" for t in tasks)
    reviewing=sum(t.status=="awaiting_review" for t in tasks)
    phase=row["status"]
    if phase=="dispatched":
        if reviewing:
            phase="awaiting_review"
        elif any(t.status in ("queued","running") for t in tasks):
            phase="in_progress"
        elif attention:
            phase="attention_required"
        else:
            phase="completed"
    return MissionStatus(mission_id=row["id"],title=request.title,status=phase,task_count=len(tasks),
                         completed=completed,attention_required=attention,awaiting_review=reviewing,
                         created_at=row["created"],approved_at=row["approved"],tasks=tasks)


def _validate_advisories(request):
    access=assert_action("automation")
    for task in request.tasks:
        if isinstance(task,AdvisoryTask):
            if access and ("generate" not in access.capabilities or not access.tenant.allow_model_processing):
                raise GovernanceError(403,"Agent processing not permitted.")
            screen_model(task.topic)


def submit(request):
    scope=processes.owner()
    _validate_advisories(request)
    payload=request.model_dump_json()
    with db() as conn:
        row=conn.execute("SELECT * FROM workforce_missions WHERE tenant=? AND principal=? AND revision=? AND event_id=?",
                         (*scope,request.event_id)).fetchone()
        if row:
            if row["request"]!=payload:
                raise MissionError(409,"Event ID already used with a different mission.")
            return _status(conn,row)
        if conn.execute("SELECT count(*) FROM workforce_missions").fetchone()[0]>=MAX_MISSIONS:
            raise MissionError(429,"Mission capacity reached.")
        limits.mission_admission(conn,scope[0])
        id=uuid4().hex
        conn.execute("""INSERT INTO workforce_missions(id,tenant,principal,revision,event_id,request,status,created)
                        VALUES(?,?,?,?,?,?,'pending_approval',?)""",(id,*scope,request.event_id,payload,jobs.now()))
        return _status(conn,_get(conn,id,scope))


def status(id):
    scope=processes.owner()
    with db() as conn:
        return _status(conn,_get(conn,id,scope))


def list_missions():
    scope=processes.owner()
    with db() as conn:
        rows=conn.execute("SELECT * FROM workforce_missions WHERE tenant=? AND principal=? AND revision=? ORDER BY created DESC,id LIMIT 100",scope).fetchall()
        return MissionList(missions=tuple(MissionSummary.model_validate(_status(conn,r).model_dump(exclude={"tasks"})) for r in rows))


def decide(decision):
    scope=processes.owner()
    with db() as conn:
        row=_get(conn,decision.mission_id,scope)
        desired="dispatched" if decision.decision=="approve" else "rejected"
        if row["status"]==desired:
            return _status(conn,row)
        if row["status"]!="pending_approval":
            raise MissionError(409,"Mission already decided.")
        if desired=="rejected":
            conn.execute("UPDATE workforce_missions SET status='rejected' WHERE id=?",(row["id"],))
            return _status(conn,_get(conn,row["id"],scope))
        request=MissionRequest.model_validate_json(row["request"])
        _validate_advisories(request)
        # No call to a provider: only admission. Existing worker runs actual jobs.
        for task in request.tasks:
            if isinstance(task,AdvisoryTask):
                job=JobRequest(template="workforce_"+ADVISORY[task.work_type],topic=task.topic)
                with within_action("generate"):
                    job_scope,route=jobs.prepare_submission(job)
                    if job_scope!=scope:
                        raise GovernanceError(403,"Mission authorization changed.")
                    child=jobs.insert_prepared(conn,job,scope,route).job_id
            else:
                process=ProcessRequest.model_validate({"event_id":"wf-"+uuid4().hex,"steps":[
                    {"kind":"automation","id":"execute","automation":task.automation.model_dump(),"next":"done"},
                    {"kind":"end","id":"done"}]})
                child=processes.insert_prepared(conn,process,processes.prepare_submission(process)).process_id
            conn.execute("INSERT INTO workforce_children VALUES(?,?,?)",(row["id"],task.id,child))
        if enabled() and read_policy()[1]!=scope[2]:
            raise GovernanceError(403,"Mission authorization changed.")
        conn.execute("UPDATE workforce_missions SET status='dispatched',approved=? WHERE id=?",(jobs.now(),row["id"]))
        return _status(conn,_get(conn,row["id"],scope))
