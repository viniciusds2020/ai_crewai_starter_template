"""Exact-version pilot approval; no new execution engine or external calls."""
from datetime import datetime,timedelta,timezone
import json
import os
from uuid import uuid4
from ..governance.policy import assert_action,GovernanceError
from ..platform import store as jobs
from ..workflows import service as workflows
from ..workflows.contracts import Draft
from ..sandbox import service as sandbox
from ..supervisor import service as supervisor
from ..process_intelligence import service as intelligence

MAX_CANDIDATES=500
MAX_OWNER=30

def active():
    mode=os.getenv("STARTER_ENTERPRISE_PILOT","off")
    if mode not in {"on","off"}:raise GovernanceError(503,"Invalid enterprise pilot mode.")
    if mode=="on" and not (supervisor.active() and intelligence.active()):
        raise GovernanceError(503,"Enterprise pilot requires sandbox, supervisor and process intelligence.")
    return mode=="on"

def preflight():
    if not active():raise GovernanceError(503,"Enterprise pilot unavailable.")

def scope(action):
    if not active():raise GovernanceError(404,"Enterprise pilot unavailable.")
    access=assert_action(action)
    if not access:raise GovernanceError(403,"Governed identity required.")
    return access.tenant.id,access.principal.id,access.revision

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS enterprise_pilot_candidates(
        id TEXT PRIMARY KEY,tenant TEXT NOT NULL,principal TEXT NOT NULL,revision TEXT NOT NULL,
        workflow_id TEXT NOT NULL,version INTEGER NOT NULL,event_id TEXT NOT NULL,
        request TEXT NOT NULL,snapshot TEXT NOT NULL,digest TEXT NOT NULL,
        state TEXT NOT NULL,reviewer TEXT,expires TEXT,created TEXT NOT NULL,updated TEXT NOT NULL,
        UNIQUE(tenant,principal,revision,event_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS enterprise_pilot_admissions(
        candidate_id TEXT NOT NULL,process_id TEXT NOT NULL UNIQUE,created TEXT NOT NULL,
        PRIMARY KEY(candidate_id,process_id))""")

def clock():return datetime.now(timezone.utc)

def owner(row):return row["tenant"],row["principal"],row["revision"]

def digest(row):
    return sandbox.hash_(sandbox.canonical([row["id"],*owner(row),row["workflow_id"],row["version"],row["event_id"],row["request"],row["snapshot"]]))

def row_for(conn,id_,own,review=False):
    r=conn.execute("SELECT * FROM enterprise_pilot_candidates WHERE id=? AND tenant=? AND revision=?",(id_,own[0],own[2])).fetchone()
    if not r or (not review and r["principal"]!=own[1]):raise GovernanceError(404,"Pilot candidate not found.")
    if review and r["principal"]==own[1]:raise GovernanceError(403,"Independent reviewer required.")
    if r["digest"]!=digest(r):raise GovernanceError(409,"Pilot evidence integrity mismatch.")
    return r

def evidence(conn,own,wid,version,case_id):
    workflows.init(conn);sandbox.init(conn);supervisor.init(conn)
    design=workflows._get(conn,wid,own)
    draft=Draft.model_validate(workflows._version(conn,design,version)["draft"])
    sandbox.require_published(conn,own,wid,version,draft)
    pub=conn.execute("SELECT * FROM sandbox_publications WHERE workflow_id=?",(wid,)).fetchone()
    case=supervisor.row_for(conn,case_id,own)
    report=supervisor.check_source(conn,case)
    if report["id"]!=pub["report_id"] or case["state"]!="acknowledged":
        raise GovernanceError(409,"Acknowledged supervision of the currently published report required.")
    result=supervisor.full(conn,case)["result"]
    if result["disposition"]!="human_review" or result["missing_specialists"]:
        raise GovernanceError(409,"Supervisor findings require remediation and new evidence.")
    return {"report_id":report["id"],"report_digest":report["digest"],"draft_hash":report["draft_hash"],
            "case_id":case_id,"supervision_digest":case["digest"]}

def check_current(conn,r):
    request=json.loads(r["request"])
    current=evidence(conn,owner(r),r["workflow_id"],r["version"],request["case_id"])
    if sandbox.canonical(current)!=r["snapshot"]:
        raise GovernanceError(409,"Pilot evidence changed; submit a new candidate.")

def count(conn,r):
    return conn.execute("SELECT count(*) FROM enterprise_pilot_admissions WHERE candidate_id=?",(r["id"],)).fetchone()[0]

def full(conn,r):
    if r["digest"]!=digest(r):raise GovernanceError(409,"Pilot evidence integrity mismatch.")
    req=json.loads(r["request"]);used=count(conn,r)
    status=r["state"]
    if status=="authorized":
        if clock()>=datetime.fromisoformat(r["expires"]):status="expired"
        elif used>=req["max_runs"]:status="exhausted"
        else:
            try:check_current(conn,r)
            except GovernanceError:status="stale"
    return {"candidate_id":r["id"],"workflow_id":r["workflow_id"],"version":r["version"],
            "state":r["state"],"status":status,"digest":r["digest"],"evidence":json.loads(r["snapshot"]),
            "evidence_ref":req["evidence_ref"],"attestations":req["attestations"],"max_runs":req["max_runs"],
            "days":req["days"],"admitted_runs":used,"expires_at":r["expires"],"created_at":r["created"],
            "limitations":"Human attestations, not independently verified live evidence or production certification."}

def create(request):
    own=scope("automation")
    if not all(request.attestations.model_dump().values()):
        raise GovernanceError(422,"Complete all pilot attestations before submission.")
    payload=sandbox.canonical(request.model_dump(mode="json"))
    with jobs.db() as conn:
        init(conn)
        prior=conn.execute("SELECT * FROM enterprise_pilot_candidates WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*own,request.event_id)).fetchone()
        if prior:
            if prior["request"]!=payload:raise GovernanceError(409,"Pilot event already used.")
            return full(conn,row_for(conn,prior["id"],own))
        snap=sandbox.canonical(evidence(conn,own,request.workflow_id,request.version,request.case_id))
        if (conn.execute("SELECT count(*) FROM enterprise_pilot_candidates").fetchone()[0]>=MAX_CANDIDATES or
            conn.execute("SELECT count(*) FROM enterprise_pilot_candidates WHERE tenant=? AND principal=? AND revision=?",own).fetchone()[0]>=MAX_OWNER):
            raise GovernanceError(429,"Pilot history capacity reached.")
        r=dict(id=uuid4().hex,tenant=own[0],principal=own[1],revision=own[2],workflow_id=request.workflow_id,
               version=request.version,event_id=request.event_id,request=payload,snapshot=snap)
        now=jobs.now()
        conn.execute("INSERT INTO enterprise_pilot_candidates VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (r["id"],*own,request.workflow_id,request.version,request.event_id,payload,snap,digest(r),"pending_review",None,None,now,now))
        return full(conn,row_for(conn,r["id"],own))

def list_candidates(review=False):
    own=scope("sandbox_review" if review else "automation")
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("SELECT * FROM enterprise_pilot_candidates WHERE tenant=? AND revision=? AND principal"+("!=" if review else "=")+"? ORDER BY created DESC,id",
                          (own[0],own[2],own[1])).fetchall()
        return [full(conn,r) for r in rows]

def detail(request,review=False):
    own=scope("sandbox_review" if review else "automation")
    with jobs.db() as conn:
        init(conn)
        return full(conn,row_for(conn,request.candidate_id,own,review))

def decide(request):
    own=scope("sandbox_review")
    with jobs.db() as conn:
        init(conn)
        r=row_for(conn,request.candidate_id,own,True)
        if r["digest"]!=request.digest:raise GovernanceError(409,"Pilot review digest mismatch.")
        expires=None
        if request.decision=="revoke":
            if r["state"]!="authorized":raise GovernanceError(409,"Pilot not authorized.")
            state="revoked";expires=r["expires"]
        else:
            if r["state"]!="pending_review":raise GovernanceError(409,"Pilot review no longer pending.")
            state="rejected"
            if request.decision=="authorize":
                check_current(conn,r)
                req=json.loads(r["request"])
                if not all(req["attestations"].values()):raise GovernanceError(409,"Incomplete attestations.")
                # One authorized pilot per saved workflow, including exhausted/expired records.
                if conn.execute("SELECT 1 FROM enterprise_pilot_candidates WHERE workflow_id=? AND state='authorized'",(r["workflow_id"],)).fetchone():
                    raise GovernanceError(409,"Revoke the previous pilot first.")
                state="authorized";expires=(clock()+timedelta(days=req["days"])).isoformat()
        conn.execute("UPDATE enterprise_pilot_candidates SET state=?,reviewer=?,expires=?,updated=? WHERE id=?",
                     (state,own[1],expires,jobs.now(),r["id"]))
        return full(conn,row_for(conn,r["id"],own,True))

def require_authorized(conn,own,wid,version):
    """Called in the native workflow admission transaction, after replay handling."""
    if not active():return None
    init(conn)
    r=conn.execute("SELECT * FROM enterprise_pilot_candidates WHERE workflow_id=? AND version=? AND tenant=? AND principal=? AND revision=? AND state='authorized'",
                   (wid,version,*own)).fetchone()
    if not r or full(conn,r)["status"]!="authorized":
        raise GovernanceError(409,"Current bounded pilot authorization required.")
    return r["id"]

def record_admission(conn,candidate_id,process_id):
    if candidate_id is not None:
        conn.execute("INSERT INTO enterprise_pilot_admissions VALUES(?,?,?)",(candidate_id,process_id,jobs.now()))
