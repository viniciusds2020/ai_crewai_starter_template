"""Exact-version owner analytics, anonymized tenant metrics, review-only improvements."""
from datetime import datetime,timedelta,timezone
import json
import os
from uuid import uuid4
from ..governance.policy import assert_action,GovernanceError
from ..processes import store as processes
from ..workflows import service as workflows
from ..sandbox.service import canonical,hash_
from ..platform import store as jobs
from .metrics import report as compute,recommendations,MAX_LINKS

MAX_PROPOSALS=500
MAX_OWNER=50

def active():
    mode=os.getenv("STARTER_PROCESS_INTELLIGENCE","off")
    if mode not in {"on","off"}:raise GovernanceError(503,"Invalid process intelligence mode.")
    if mode=="on" and not workflows.active():raise GovernanceError(503,"Process intelligence requires workflow builder.")
    return mode=="on"

def scope(action):
    if not active():raise GovernanceError(404,"Process intelligence unavailable.")
    a=assert_action(action)
    if not a:raise GovernanceError(403,"Governed identity required.")
    return a.tenant.id,a.principal.id,a.revision

def preflight():
    if not active():raise GovernanceError(503,"Process intelligence unavailable.")

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS process_improvement_proposals(
        id TEXT PRIMARY KEY,tenant TEXT NOT NULL,principal TEXT NOT NULL,revision TEXT NOT NULL,
        workflow_id TEXT NOT NULL,version INTEGER NOT NULL,days INTEGER NOT NULL,event_id TEXT NOT NULL,
        recommendation TEXT NOT NULL,evidence_digest TEXT NOT NULL,snapshot TEXT NOT NULL,digest TEXT NOT NULL,
        state TEXT NOT NULL,reviewer TEXT,created TEXT NOT NULL,updated TEXT NOT NULL,
        UNIQUE(tenant,principal,revision,event_id),
        UNIQUE(workflow_id,version,recommendation,evidence_digest))""")

def clock():return datetime.now(timezone.utc)

def window(days):
    end=clock()
    start=(end-timedelta(days=days-1)).replace(hour=0,minute=0,second=0,microsecond=0)
    return start,end

def _report(conn,own,days,workflow_id=None,version=None):
    workflows.init(conn)
    start,end=window(days)
    detail=workflow_id is not None
    args=[own[0],own[2],start.isoformat(),end.isoformat()]
    where=""
    if detail:
        workflows._get(conn,workflow_id,own)
        if not conn.execute("SELECT 1 FROM workflow_versions WHERE workflow_id=? AND version=?",(workflow_id,version)).fetchone():
            raise GovernanceError(404,"Workflow version not found.")
        where=" AND d.principal=? AND d.id=? AND r.version=?"
        args.extend([own[1],workflow_id,version])
    links=conn.execute("""SELECT r.workflow_id,r.version,r.event_id,r.process_id,d.tenant,d.principal,d.revision
        FROM workflow_runs r JOIN workflow_designs d ON d.id=r.workflow_id
        WHERE d.tenant=? AND d.revision=? AND r.created BETWEEN ? AND ?"""+where+
        " ORDER BY r.created DESC,r.process_id LIMIT ?",(*args,MAX_LINKS+1)).fetchall()
    metrics=compute(conn,links,end,detail=detail)
    rec=recommendations(metrics)
    result={"days":days,"start_utc":start.isoformat(),"as_of_utc":end.isoformat(),
            "scope":"workflow_version" if detail else "tenant_aggregate",
            "metrics":metrics,"recommendations":rec,"llm_calls":0,"external_calls":0}
    if detail:
        result.update(workflow_id=workflow_id,version=version)
        # Excludes as_of and dynamic wall-clock time; data-derived metrics are stable
        # until the cohort or source records change.
        result["evidence_digest"]=hash_(canonical([workflow_id,version,days,start.isoformat(),metrics,rec]))
    return result

def workflow_report(request):
    own=scope("automation")
    with processes.db() as conn:
        return _report(conn,own,request.days,request.workflow_id,request.version)

def tenant_report(request):
    own=scope("saas_usage")
    with processes.db() as conn:
        return _report(conn,own,request.days)

def owner(row):return row["tenant"],row["principal"],row["revision"]

def digest(row):
    return hash_(canonical([row[k] for k in ("id","tenant","principal","revision","workflow_id","version","days","recommendation","evidence_digest","snapshot")]))

def get(conn,id_,own,review=False):
    r=conn.execute("SELECT * FROM process_improvement_proposals WHERE id=? AND tenant=? AND revision=?",(id_,own[0],own[2])).fetchone()
    if not r or (not review and r["principal"]!=own[1]):raise GovernanceError(404,"Improvement proposal not found.")
    if review and r["principal"]==own[1]:raise GovernanceError(403,"Independent reviewer required.")
    if r["digest"]!=digest(r):raise GovernanceError(409,"Proposal integrity mismatch.")
    return r

def summary(r):
    return {k:r[k] for k in ("workflow_id","version","recommendation","state","created","updated")}|{"proposal_id":r["id"]}

def full(r):
    return {**summary(r),"digest":r["digest"],"evidence":json.loads(r["snapshot"]),
            "workflow_modified":False,"publication_authorized":False}

def propose(request):
    own=scope("automation")
    with processes.db() as conn:
        init(conn)
        prior=conn.execute("SELECT * FROM process_improvement_proposals WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*own,request.event_id)).fetchone()
        if prior:
            if (prior["workflow_id"],prior["version"],prior["days"],prior["recommendation"],prior["evidence_digest"])!=(request.workflow_id,request.version,request.days,request.recommendation,request.evidence_digest):
                raise GovernanceError(409,"Improvement event already used.")
            return full(get(conn,prior["id"],own))
        current=_report(conn,own,request.days,request.workflow_id,request.version)
        if current["evidence_digest"]!=request.evidence_digest:raise GovernanceError(409,"Evidence changed; refresh the report.")
        recommendation=next((r for r in current["recommendations"] if r["code"]==request.recommendation),None)
        if recommendation is None:raise GovernanceError(422,"Recommendation not supported by the current evidence.")
        if conn.execute("SELECT 1 FROM process_improvement_proposals WHERE workflow_id=? AND version=? AND recommendation=? AND evidence_digest=?",(request.workflow_id,request.version,request.recommendation,request.evidence_digest)).fetchone():
            raise GovernanceError(409,"Evidence already has an improvement proposal.")
        if (conn.execute("SELECT count(*) FROM process_improvement_proposals").fetchone()[0]>=MAX_PROPOSALS or
            conn.execute("SELECT count(*) FROM process_improvement_proposals WHERE tenant=? AND principal=? AND revision=?",own).fetchone()[0]>=MAX_OWNER):
            raise GovernanceError(429,"Improvement proposal capacity reached.")
        snapshot=canonical({"recommendation":recommendation,"days":request.days,"start_utc":current["start_utc"],
                            "as_of_utc":current["as_of_utc"],"required_next_steps":["human_review","edit_new_version_if_needed","sandbox_tests","independent_publication"]})
        stamp=jobs.now()
        row={"id":uuid4().hex,"tenant":own[0],"principal":own[1],"revision":own[2],"workflow_id":request.workflow_id,
             "version":request.version,"days":request.days,"event_id":request.event_id,"recommendation":request.recommendation,
             "evidence_digest":request.evidence_digest,"snapshot":snapshot}
        conn.execute("INSERT INTO process_improvement_proposals VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'proposed',NULL,?,?)",
                     (*row.values(),digest(row),stamp,stamp))
        return full(get(conn,row["id"],own))

def list_proposals(review=False):
    own=scope("sandbox_review" if review else "automation")
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("SELECT * FROM process_improvement_proposals WHERE tenant=? AND revision=? ORDER BY updated DESC,id",(own[0],own[2]))
        return {"proposals":[summary(r) for r in rows if (r["principal"]!=own[1] if review else r["principal"]==own[1])]}

def detail(request,review=False):
    own=scope("sandbox_review" if review else "automation")
    with jobs.db() as conn:
        init(conn)
        return full(get(conn,request.proposal_id,own,review))

def decide(request):
    own=scope("sandbox_review")
    with jobs.db() as conn:
        init(conn)
        r=get(conn,request.proposal_id,own,True)
        if r["state"]!="proposed" or r["digest"]!=request.digest:raise GovernanceError(409,"Improvement review no longer valid.")
        state="acknowledged" if request.decision=="acknowledge" else "changes_requested"
        conn.execute("UPDATE process_improvement_proposals SET state=?,reviewer=?,updated=? WHERE id=?",(state,own[1],jobs.now(),r["id"]))
        return full(get(conn,r["id"],own,True))
