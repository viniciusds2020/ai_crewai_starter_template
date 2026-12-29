"""Private, versioned workflow designs. No independent execution engine."""
from hashlib import sha256
import os
from uuid import uuid4

from pydantic import ValidationError
from ..governance.policy import enabled, saas_enabled, GovernanceError, assert_action
from ..platform import store as jobs
from ..processes import store as processes
from ..processes.contracts import ProcessRequest, AgentStep
from .contracts import Draft

MAX_DESIGNS=500
MAX_OWNER=30
MAX_VERSIONS=20
MAX_BYTES=128_000
MAX_TOTAL_BYTES=64*1024*1024
MAX_RUNS=5000


def active():
    mode=os.getenv("STARTER_WORKFLOW_BUILDER","off")
    if mode not in {"on","off"}:
        raise GovernanceError(503,"Invalid workflow builder mode.")
    if mode=="on" and (not enabled() or not saas_enabled()):
        raise GovernanceError(503,"Workflow builder requires enforced SaaS governance.")
    return mode=="on"


def scope():
    if not active():
        raise GovernanceError(404,"Workflow builder unavailable.")
    access=assert_action("automation")
    if access is None:
        raise GovernanceError(403,"Workflow builder requires a governed principal.")
    return (access.tenant.id,access.principal.id,access.revision)


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS workflow_designs (
        id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, revision TEXT NOT NULL,
        event_id TEXT NOT NULL, title TEXT NOT NULL, latest_version INTEGER NOT NULL,
        created TEXT NOT NULL, updated TEXT NOT NULL,
        UNIQUE(tenant,principal,revision,event_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workflow_versions (
        workflow_id TEXT NOT NULL, version INTEGER NOT NULL, draft TEXT NOT NULL,
        created TEXT NOT NULL, PRIMARY KEY(workflow_id,version))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workflow_runs (
        workflow_id TEXT NOT NULL, version INTEGER NOT NULL, event_id TEXT NOT NULL,
        process_id TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(workflow_id,version,event_id))""")


def _compile(draft,event_id):
    try:
        return ProcessRequest(event_id=event_id,steps=draft.steps)
    except ValidationError:
        raise GovernanceError(422,"Invalid workflow graph; verify forward edges, reachability and branch source.") from None


def validate(draft):
    scope()
    process=_compile(draft,"workflow_validation")
    # Authoritative permission and model screening; no queue/billing reservation.
    processes.prepare_submission(process)
    return {"valid":True,"steps":len(process.steps),
            "agent_steps":sum(isinstance(s,AgentStep) for s in process.steps),
            "estimated_model_calls":None,"execution":"not_started"}


def _payload(draft):
    validate(draft)
    payload=draft.model_dump_json()
    if len(payload.encode())>MAX_BYTES:
        raise GovernanceError(422,"Workflow design too large.")
    return payload


def _storage_budget(conn,payload):
    size=conn.execute("SELECT coalesce(sum(length(CAST(draft AS BLOB))),0) FROM workflow_versions").fetchone()[0]
    if size+len(payload.encode())>MAX_TOTAL_BYTES:
        raise GovernanceError(429,"Workflow storage capacity reached.")


def _get(conn,id_,owner):
    row=conn.execute("SELECT * FROM workflow_designs WHERE id=? AND tenant=? AND principal=? AND revision=?",(id_,*owner)).fetchone()
    if row is None:
        raise GovernanceError(404,"Workflow not found.")
    return row


def _summary(row):
    return {"workflow_id":row["id"],"title":row["title"],"latest_version":row["latest_version"],
            "created_at":row["created"],"updated_at":row["updated"]}


def _version(conn,row,version=None):
    version=version if version is not None else row["latest_version"]
    item=conn.execute("SELECT draft,created FROM workflow_versions WHERE workflow_id=? AND version=?",(row["id"],version)).fetchone()
    if item is None:
        raise GovernanceError(404,"Workflow version not found.")
    draft=Draft.model_validate_json(item["draft"])
    versions=[v[0] for v in conn.execute("SELECT version FROM workflow_versions WHERE workflow_id=? ORDER BY version DESC",(row["id"],))]
    runs=[dict(r) for r in conn.execute("SELECT version,process_id,created AS created_at FROM workflow_runs WHERE workflow_id=? ORDER BY created DESC,process_id LIMIT 25",(row["id"],))]
    return {**_summary(row),"version":version,"version_created_at":item["created"],
            "draft":draft.model_dump(mode="json"),"versions":versions,"runs":runs}


def list_designs():
    owner=scope()
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("SELECT * FROM workflow_designs WHERE tenant=? AND principal=? AND revision=? ORDER BY updated DESC,id LIMIT ?",(*owner,MAX_OWNER))
        return {"workflows":[_summary(r) for r in rows]}


def get(ref):
    owner=scope()
    with jobs.db() as conn:
        init(conn)
        return _version(conn,_get(conn,ref.workflow_id,owner),ref.version)


def insert_prepared(conn,owner,event_id,draft,payload,*,allow_existing=True):
    if owner!=scope():
        raise GovernanceError(403,"Workflow authorization changed.")
    if payload!=draft.model_dump_json() or len(payload.encode())>MAX_BYTES:
        raise GovernanceError(422,"Invalid prepared workflow design.")
    init(conn)
    row=conn.execute("SELECT * FROM workflow_designs WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*owner,event_id)).fetchone()
    if row:
        if not allow_existing:
            raise GovernanceError(409,"Workflow event ID already exists.")
        original=conn.execute("SELECT draft FROM workflow_versions WHERE workflow_id=? AND version=1",(row["id"],)).fetchone()
        if original is None or original["draft"]!=payload:
            raise GovernanceError(409,"Workflow event ID already used with another design.")
        return _version(conn,row,1)
    if (conn.execute("SELECT count(*) FROM workflow_designs").fetchone()[0]>=MAX_DESIGNS or
        conn.execute("SELECT count(*) FROM workflow_designs WHERE tenant=? AND principal=? AND revision=?",owner).fetchone()[0]>=MAX_OWNER):
        raise GovernanceError(429,"Workflow design capacity reached.")
    _storage_budget(conn,payload)
    id_=uuid4().hex
    stamp=jobs.now()
    conn.execute("INSERT INTO workflow_designs VALUES(?,?,?,?,?,?,1,?,?)",
                 (id_,*owner,event_id,draft.title,stamp,stamp))
    conn.execute("INSERT INTO workflow_versions VALUES(?,1,?,?)",(id_,payload,stamp))
    return _version(conn,_get(conn,id_,owner),1)


def create(request):
    owner=scope()
    payload=_payload(request.draft)
    with jobs.db() as conn:
        return insert_prepared(conn,owner,request.event_id,request.draft,payload)

def update(request):
    owner=scope()
    payload=_payload(request.draft)
    with jobs.db() as conn:
        init(conn)
        row=_get(conn,request.workflow_id,owner)
        latest=row["latest_version"]
        current=conn.execute("SELECT draft FROM workflow_versions WHERE workflow_id=? AND version=?",(row["id"],latest)).fetchone()
        # Same edit retry after a lost response, or no-op save, creates no new version.
        if current and current["draft"]==payload and request.expected_version in {latest,latest-1}:
            return _version(conn,row,latest)
        if latest!=request.expected_version:
            raise GovernanceError(409,"Workflow version changed; reload before saving.")
        if latest>=MAX_VERSIONS:
            raise GovernanceError(429,"Workflow version capacity reached.")
        _storage_budget(conn,payload)
        stamp=jobs.now()
        conn.execute("INSERT INTO workflow_versions VALUES(?,?,?,?)",(row["id"],latest+1,payload,stamp))
        conn.execute("UPDATE workflow_designs SET latest_version=?,title=?,updated=? WHERE id=?",
                     (latest+1,request.draft.title,stamp,row["id"]))
        return _version(conn,_get(conn,row["id"],owner),latest+1)


def run(request):
    owner=scope()
    # Version and run event deterministically map to a process event ID. Existing
    # process idempotency, quota and billing admission remain in the same DB tx.
    event="wf_"+sha256(f"{request.workflow_id}:{request.version}:{request.event_id}".encode()).hexdigest()[:60]
    with processes.db() as conn:
        init(conn)
        version=_version(conn,_get(conn,request.workflow_id,owner),request.version)
        draft=Draft.model_validate(version["draft"])
        process=_compile(draft,event)
        checked=processes.prepare_submission(process,conn=conn)
        if checked!=owner:
            raise GovernanceError(403,"Workflow authorization changed.")
        prior=conn.execute("SELECT process_id FROM workflow_runs WHERE workflow_id=? AND version=? AND event_id=?",
                           (request.workflow_id,request.version,request.event_id)).fetchone()
        if prior:
            # Even if an operator removed a process row, never bill a replay.
            return processes._status(conn,processes._get(conn,prior["process_id"],owner))
        from ..sandbox import service as sandbox
        sandbox.require_published(conn,owner,request.workflow_id,request.version,draft)
        from ..enterprise_pilot import service as pilot
        candidate=pilot.require_authorized(conn,owner,request.workflow_id,request.version)
        if conn.execute("SELECT count(*) FROM workflow_runs").fetchone()[0]>=MAX_RUNS:
            raise GovernanceError(429,"Workflow run history capacity reached.")
        result=processes.insert_prepared(conn,process,owner)
        conn.execute("INSERT INTO workflow_runs VALUES(?,?,?,?,?)",
                     (request.workflow_id,request.version,request.event_id,result.process_id,jobs.now()))
        pilot.record_admission(conn,candidate,result.process_id)
        return result


def preflight():
    if not active():
        raise GovernanceError(503,"Workflow builder not enabled.")
    with jobs.db() as conn:
        init(conn)
