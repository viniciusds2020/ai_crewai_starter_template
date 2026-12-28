"""Owner-scoped immutable simulation evidence, independently governed publication."""
import json
import os
from hashlib import sha256
from uuid import uuid4
from ..governance.policy import assert_action, GovernanceError
from ..platform import store as jobs
from ..processes import store as processes
from ..workflows import service as workflows
from ..workflows.contracts import Draft
from .engine import suite, ENGINE_VERSION

MAX_REPORTS=1000
MAX_OWNER=50
MAX_BYTES=32*1024*1024

def active():
    mode=os.getenv("STARTER_AUTOMATION_SANDBOX","off")
    if mode not in {"on","off"}:raise GovernanceError(503,"Invalid sandbox mode.")
    if mode=="on" and not workflows.active():raise GovernanceError(503,"Sandbox requires workflow builder.")
    return mode=="on"

def scope(action):
    if not active():raise GovernanceError(404,"Sandbox unavailable.")
    a=assert_action(action)
    if not a:raise GovernanceError(403,"Governed sandbox identity required.")
    return a.tenant.id,a.principal.id,a.revision

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS sandbox_reports(
        id TEXT PRIMARY KEY,workflow_id TEXT NOT NULL,version INTEGER NOT NULL,
        tenant TEXT NOT NULL,principal TEXT NOT NULL,revision TEXT NOT NULL,event_id TEXT NOT NULL,
        suite_hash TEXT NOT NULL,draft_hash TEXT NOT NULL,body TEXT NOT NULL,digest TEXT NOT NULL,
        state TEXT NOT NULL,reviewer TEXT,created TEXT NOT NULL,updated TEXT NOT NULL,
        UNIQUE(tenant,principal,revision,event_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sandbox_publications(
        workflow_id TEXT PRIMARY KEY,report_id TEXT NOT NULL,version INTEGER NOT NULL,
        tenant TEXT NOT NULL,principal TEXT NOT NULL,revision TEXT NOT NULL)""")

def preflight():
    if not active():raise GovernanceError(503,"Sandbox unavailable.")

def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def hash_(x):return sha256(x.encode()).hexdigest()

def draft_hash(draft):return hash_(canonical(draft.model_dump(mode="json")))

def evidence_digest(row):
    return hash_(canonical([row[k] for k in ("id","workflow_id","version","tenant","principal","revision","suite_hash","draft_hash","body")]))

def row_for(conn,id_,own,review=False):
    row=conn.execute("SELECT * FROM sandbox_reports WHERE id=? AND tenant=? AND revision=?",(id_,own[0],own[2])).fetchone()
    if not row or (not review and row["principal"]!=own[1]):
        raise GovernanceError(404,"Sandbox report not found.")
    if review and row["principal"]==own[1]:raise GovernanceError(403,"Independent reviewer required.")
    if row["digest"]!=evidence_digest(row):raise GovernanceError(409,"Report integrity mismatch.")
    return row

def summary(row):
    r=json.loads(row["body"])
    return {"report_id":row["id"],"workflow_id":row["workflow_id"],"version":row["version"],"state":row["state"],
            "passed":r["passed"],"created_at":row["created"],"updated_at":row["updated"]}

def full(row):
    return {**summary(row),"digest":row["digest"],"report":json.loads(row["body"])}

def run(request):
    own=scope("automation")
    request_hash=hash_(canonical(request.model_dump(mode="json")))
    with jobs.db() as conn:
        workflows.init(conn);init(conn)
        design=workflows._get(conn,request.workflow_id,own)
        draft=Draft.model_validate(workflows._version(conn,design,request.version)["draft"])
        process=workflows._compile(draft,"sandbox_test")
        if processes.prepare_submission(process,conn=conn)!=own:raise GovernanceError(403,"Workflow authorization changed.")
        existing=conn.execute("SELECT * FROM sandbox_reports WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*own,request.event_id)).fetchone()
        if existing:
            if existing["suite_hash"]!=request_hash:raise GovernanceError(409,"Sandbox event already used.")
            return full(row_for(conn,existing["id"],own))
        report=suite(process,request.scenarios,request.assumed_agent_job_brl_cents)
        body=canonical(report)
        if (conn.execute("SELECT count(*) FROM sandbox_reports").fetchone()[0]>=MAX_REPORTS or
            conn.execute("SELECT count(*) FROM sandbox_reports WHERE tenant=? AND principal=? AND revision=?",own).fetchone()[0]>=MAX_OWNER or
            conn.execute("SELECT coalesce(sum(length(CAST(body AS BLOB))),0) FROM sandbox_reports").fetchone()[0]+len(body.encode())>MAX_BYTES):
            raise GovernanceError(429,"Sandbox report capacity reached.")
        stamp=jobs.now()
        row={"id":uuid4().hex,"workflow_id":request.workflow_id,"version":request.version,
             "tenant":own[0],"principal":own[1],"revision":own[2],"event_id":request.event_id,
             "suite_hash":request_hash,"draft_hash":draft_hash(draft),"body":body}
        digest=evidence_digest(row)
        conn.execute("""INSERT INTO sandbox_reports VALUES(?,?,?,?,?,?,?,?,?,?,?,'tested',NULL,?,?)""",
                     (*row.values(),digest,stamp,stamp))
        return full(row_for(conn,row["id"],own))

def list_reports(review=False):
    own=scope("sandbox_review" if review else "automation")
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("SELECT * FROM sandbox_reports WHERE tenant=? AND revision=? ORDER BY updated DESC,id",(own[0],own[2]))
        return {"reports":[summary(r) for r in rows if (r["principal"]!=own[1] and r["state"] in {"pending_review","published"} if review else r["principal"]==own[1])][:MAX_REPORTS]}

def detail(ref,review=False):
    own=scope("sandbox_review" if review else "automation")
    with jobs.db() as conn:
        init(conn)
        row=row_for(conn,ref.report_id,own,review)
        if review and row["state"] not in {"pending_review","published"}:raise GovernanceError(404,"Report unavailable for review.")
        return full(row)

def request_review(ref):
    own=scope("automation")
    with jobs.db() as conn:
        init(conn)
        r=row_for(conn,ref.report_id,own)
        report=json.loads(r["body"])
        if not report["passed"] or report["engine_version"]!=ENGINE_VERSION:raise GovernanceError(409,"Passing current test report required.")
        if r["state"]=="pending_review":return full(r)
        if r["state"]!="tested":raise GovernanceError(409,"Report cannot be submitted again.")
        conn.execute("UPDATE sandbox_reports SET state='pending_review',updated=? WHERE id=?",(jobs.now(),r["id"]))
        return full(row_for(conn,r["id"],own))

def decision(request):
    own=scope("sandbox_review")
    with jobs.db() as conn:
        init(conn);workflows.init(conn)
        r=row_for(conn,request.report_id,own,True)
        if request.digest!=r["digest"]:raise GovernanceError(409,"Review digest changed.")
        if request.decision=="revoke":
            if r["state"]!="published":raise GovernanceError(409,"Report is not published.")
            conn.execute("DELETE FROM sandbox_publications WHERE workflow_id=? AND report_id=?",(r["workflow_id"],r["id"]))
            state="revoked"
        else:
            if r["state"]!="pending_review":raise GovernanceError(409,"Report is not awaiting review.")
            state="rejected"
            if request.decision=="publish":
                report=json.loads(r["body"])
                if not report["passed"] or report["engine_version"]!=ENGINE_VERSION:raise GovernanceError(409,"Passing current test report required.")
                owner=(r["tenant"],r["principal"],r["revision"])
                design=workflows._get(conn,r["workflow_id"],owner)
                draft=Draft.model_validate(workflows._version(conn,design,r["version"])["draft"])
                if draft_hash(draft)!=r["draft_hash"]:raise GovernanceError(409,"Workflow version changed.")
                previous=conn.execute("SELECT report_id FROM sandbox_publications WHERE workflow_id=?",(r["workflow_id"],)).fetchone()
                if previous:
                    conn.execute("UPDATE sandbox_reports SET state='superseded',updated=? WHERE id=?",(jobs.now(),previous["report_id"]))
                conn.execute("INSERT OR REPLACE INTO sandbox_publications VALUES(?,?,?,?,?,?)",(r["workflow_id"],r["id"],r["version"],*owner))
                state="published"
        conn.execute("UPDATE sandbox_reports SET state=?,reviewer=?,updated=? WHERE id=?",(state,own[1],jobs.now(),r["id"]))
        return full(row_for(conn,r["id"],own,True))

def require_published(conn,own,workflow_id,version,draft):
    """Admission only; already queued processes keep existing native semantics."""
    if not active():return
    init(conn)
    pub=conn.execute("SELECT * FROM sandbox_publications WHERE workflow_id=? AND version=? AND tenant=? AND principal=? AND revision=?",(workflow_id,version,*own)).fetchone()
    if not pub:raise GovernanceError(409,"Publish a passing sandbox report for this workflow version first.")
    r=row_for(conn,pub["report_id"],own)
    report=json.loads(r["body"])
    if r["workflow_id"]!=workflow_id or r["version"]!=version or r["state"]!="published" or not report["passed"] or report["engine_version"]!=ENGINE_VERSION or draft_hash(draft)!=r["draft_hash"]:
        raise GovernanceError(409,"Published test evidence is stale.")
