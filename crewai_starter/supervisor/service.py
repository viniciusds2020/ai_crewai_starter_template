"""Durable advisory cases, metered jobs, explicit retries and independent review."""
import json
import os
from uuid import uuid4
from ..governance.policy import assert_action,GovernanceError
from ..platform import store as jobs
from ..platform.contracts import JobRequest
from ..sandbox import service as sandbox
from ..sandbox.engine import ENGINE_VERSION
from .contracts import ROLES,SpecialistDraft

MAX_CASES=250
MAX_OWNER=20

def active():
    mode=os.getenv("STARTER_MULTI_AGENT_SUPERVISOR","off")
    if mode not in {"on","off"}:raise GovernanceError(503,"Invalid supervisor mode.")
    if mode=="on" and not sandbox.active():raise GovernanceError(503,"Supervisor requires automation sandbox.")
    return mode=="on"

def scope(action):
    if not active():raise GovernanceError(404,"Supervisor unavailable.")
    a=assert_action(action)
    if not a or (action=="generate" and ("automation" not in a.capabilities or not a.tenant.allow_model_processing)):
        raise GovernanceError(403,"Supervisor authorization required.")
    return a.tenant.id,a.principal.id,a.revision

def preflight():
    if not active():raise GovernanceError(503,"Supervisor unavailable.")

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS supervisor_cases(
        id TEXT PRIMARY KEY,tenant TEXT NOT NULL,principal TEXT NOT NULL,revision TEXT NOT NULL,
        report_id TEXT NOT NULL,report_digest TEXT NOT NULL,event_id TEXT NOT NULL,
        evidence TEXT NOT NULL,state TEXT NOT NULL,snapshot TEXT,digest TEXT,reviewer TEXT,
        created TEXT NOT NULL,updated TEXT NOT NULL,
        UNIQUE(tenant,principal,revision,event_id),UNIQUE(tenant,principal,revision,report_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS supervisor_attempts(
        case_id TEXT NOT NULL,specialist TEXT NOT NULL,attempt INTEGER NOT NULL,
        event_id TEXT NOT NULL,job_id TEXT NOT NULL UNIQUE,
        PRIMARY KEY(case_id,specialist,attempt),UNIQUE(case_id,event_id))""")

def aggregate(report):
    """Strict projection: no IDs, names, prompts, records or model-written text."""
    runs=report["scenarios"];cov=report["coverage"]
    return {"coverage":{"passed":report["passed"],"missing_steps":len(cov["missing_steps"]),
             "missing_branches":len(cov["missing_branches"]),"missing_approvals":len(cov["missing_approvals"]),
             "missing_agents":len(cov["missing_agents"]),"completed_scenario":cov["completed_scenario"]},
            "checks":{"scenarios":len(runs),"passed":sum(r["passed"] for r in runs),
                      "path_mismatches":sum(not r["checks"]["path"] for r in runs),
                      "status_mismatches":sum(not r["checks"]["status"] for r in runs),
                      "result_mismatches":sum(not r["checks"]["results"] for r in runs)},
            "simulated_outcomes":{"completed":sum(r["status"]=="completed" for r in runs),
                                  "rejected":sum(r["status"]=="rejected" for r in runs),
                                  "failed":sum(r["status"]=="failed" for r in runs),
                                  "agent_jobs":sum(r["estimated_agent_jobs"] for r in runs)},
            "estimated_cost":{"hypothetical_brl_cents":sum(r["estimated_agent_cost_brl_cents"] for r in runs)
                if all(r["estimated_agent_cost_brl_cents"] is not None for r in runs) else None},
            "limitations":"Synthetic evidence only; no real model, tool, production, security or compliance validation."}

def row_for(conn,id_,own,review=False):
    r=conn.execute("SELECT * FROM supervisor_cases WHERE id=? AND tenant=? AND revision=?",(id_,own[0],own[2])).fetchone()
    if not r or (not review and r["principal"]!=own[1]):raise GovernanceError(404,"Supervision case not found.")
    if review:
        if r["principal"]==own[1]:raise GovernanceError(403,"Independent reviewer required.")
        if r["state"]=="open":raise GovernanceError(404,"Case unavailable for review.")
    return r

def owner(row):return row["tenant"],row["principal"],row["revision"]

def check_source(conn,row):
    sandbox.init(conn)
    source=sandbox.row_for(conn,row["report_id"],owner(row))
    report=json.loads(source["body"])
    if (source["digest"]!=row["report_digest"] or report["engine_version"]!=ENGINE_VERSION or
        sandbox.canonical(aggregate(report))!=row["evidence"]):
        raise GovernanceError(409,"Sandbox evidence changed.")
    return source

def job_request(role):return JobRequest(template="supervisor_review",topic="supervisor:"+role)

def enqueue(conn,row,role,attempt,event):
    req=job_request(role)
    own,route=jobs.prepare_submission(req,allow_supervisor=True)
    if own!=owner(row):raise GovernanceError(403,"Supervisor authorization changed.")
    job=jobs.insert_prepared(conn,req,own,route,allow_supervisor=True)
    conn.execute("INSERT INTO supervisor_attempts VALUES(?,?,?,?,?)",(row["id"],role,attempt,event,job.job_id))
    return job

def members(conn,row):
    entries=[]
    for role in ROLES:
        attempts=conn.execute("SELECT * FROM supervisor_attempts WHERE case_id=? AND specialist=? ORDER BY attempt",(row["id"],role)).fetchall()
        if not attempts:raise GovernanceError(409,"Specialist admission missing.")
        history=[]
        for a in attempts:
            job=jobs._get(conn,a["job_id"],owner(row))
            if job["template"]!="supervisor_review" or job["request"]!=job_request(role).model_dump_json():
                raise GovernanceError(409,"Specialist job mismatch.")
            status=jobs._status(job).model_dump(mode="json")
            history.append({"attempt":a["attempt"],"job":status})
        entry={"specialist":role,"attempt":attempts[-1]["attempt"],"job":status,"history":history}
        if job["status"] in {"review","approved"} and job["draft"]:
            draft=SpecialistDraft.model_validate_json(job["draft"])
            if draft.specialist!=role or draft.job_id!=job["id"]:raise GovernanceError(409,"Specialist result mismatch.")
            entry["assessment"]=draft.assessment.model_dump(mode="json")
        entries.append(entry)
    return entries

def summary(r):return {"case_id":r["id"],"report_id":r["report_id"],"state":r["state"],"created_at":r["created"],"updated_at":r["updated"]}

def synthesis(row,entries):
    e=json.loads(row["evidence"])
    missing=[x["specialist"] for x in entries if x["job"]["status"]!="approved" or "assessment" not in x]
    findings=[f for x in entries if x["job"]["status"]=="approved" for f in x.get("assessment",{}).get("findings",[])]
    verdicts=[x["assessment"]["verdict"] for x in entries if x["job"]["status"]=="approved" and "assessment" in x]
    if missing or not e["coverage"]["passed"] or "escalate" in verdicts or any(f["severity"]=="high" for f in findings):
        disposition="escalate"
    elif "revise" in verdicts or findings:disposition="revise"
    else:disposition="human_review"
    return {"disposition":disposition,"missing_specialists":missing,"evidence":e,"specialists":entries,
            "advisory_only":True,"publication_authorized":False}

def snapshot_digest(r,snapshot):
    return sandbox.hash_(sandbox.canonical([r["id"],*owner(r),r["report_id"],r["report_digest"],snapshot]))

def full(conn,r):
    if r["snapshot"]:
        result=json.loads(r["snapshot"])
        if r["digest"]!=snapshot_digest(r,result):raise GovernanceError(409,"Review snapshot integrity mismatch.")
    else:
        result=synthesis(r,members(conn,r))
    return {**summary(r),"review_digest":r["digest"],"result":result}

def create(request):
    own=scope("generate")
    with jobs.db() as conn:
        init(conn);sandbox.init(conn)
        r=conn.execute("SELECT * FROM supervisor_cases WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*own,request.event_id)).fetchone()
        if r:
            if r["report_id"]!=request.report_id:raise GovernanceError(409,"Supervisor event already used.")
            check_source(conn,r)
            return full(conn,r)
        if conn.execute("SELECT 1 FROM supervisor_cases WHERE tenant=? AND principal=? AND revision=? AND report_id=?",(*own,request.report_id)).fetchone():
            raise GovernanceError(409,"Report already has a supervision case.")
        source=sandbox.row_for(conn,request.report_id,own)
        report=json.loads(source["body"])
        if report["engine_version"]!=ENGINE_VERSION:raise GovernanceError(409,"Retest the workflow first.")
        if (conn.execute("SELECT count(*) FROM supervisor_cases").fetchone()[0]>=MAX_CASES or
            conn.execute("SELECT count(*) FROM supervisor_cases WHERE tenant=? AND principal=? AND revision=?",own).fetchone()[0]>=MAX_OWNER):
            raise GovernanceError(429,"Supervisor case capacity reached.")
        id_=uuid4().hex;stamp=jobs.now()
        conn.execute("INSERT INTO supervisor_cases VALUES(?,?,?,?,?,?,?,?,'open',NULL,NULL,NULL,?,?)",
                     (id_,*own,request.report_id,source["digest"],request.event_id,sandbox.canonical(aggregate(report)),stamp,stamp))
        r=row_for(conn,id_,own)
        for role in ROLES:enqueue(conn,r,role,1,"initial-"+role)
        return full(conn,r)

def retry(request):
    own=scope("generate")
    if request.event_id.startswith("initial-"):raise GovernanceError(422,"Reserved retry event.")
    with jobs.db() as conn:
        init(conn);r=row_for(conn,request.case_id,own);check_source(conn,r)
        prior=conn.execute("SELECT * FROM supervisor_attempts WHERE case_id=? AND event_id=?",(r["id"],request.event_id)).fetchone()
        if prior:
            if prior["specialist"]!=request.specialist:raise GovernanceError(409,"Retry event already used.")
            return full(conn,r)
        if r["state"]!="open":raise GovernanceError(409,"Case already submitted for review.")
        member=next(x for x in members(conn,r) if x["specialist"]==request.specialist)
        if member["attempt"]>=2 or member["job"]["status"] not in {"failed","cancelled","rejected"}:
            raise GovernanceError(409,"Only one explicit retry after a terminal unsuccessful attempt is permitted.")
        enqueue(conn,r,request.specialist,2,request.event_id)
        conn.execute("UPDATE supervisor_cases SET updated=? WHERE id=?",(jobs.now(),r["id"]))
        return full(conn,row_for(conn,r["id"],own))

def assert_worker(row):
    own=scope("generate")
    with jobs.db() as conn:
        init(conn)
        attempt=conn.execute("SELECT * FROM supervisor_attempts WHERE job_id=?",(row["id"],)).fetchone()
        if not attempt:raise GovernanceError(403,"Supervisor admission missing.")
        r=row_for(conn,attempt["case_id"],own)
        if r["state"]!="open" or row["request"]!=job_request(attempt["specialist"]).model_dump_json():
            raise GovernanceError(403,"Supervisor authorization changed.")
        check_source(conn,r)
        return attempt["specialist"],r["evidence"]

def list_cases(review=False):
    own=scope("sandbox_review" if review else "generate")
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("SELECT * FROM supervisor_cases WHERE tenant=? AND revision=? ORDER BY updated DESC,id",(own[0],own[2]))
        return {"cases":[summary(r) for r in rows if (r["principal"]!=own[1] and r["state"]!="open" if review else r["principal"]==own[1])]}

def detail(request,review=False):
    own=scope("sandbox_review" if review else "generate")
    with jobs.db() as conn:
        init(conn)
        return full(conn,row_for(conn,request.case_id,own,review))

def submit_review(request):
    own=scope("generate")
    with jobs.db() as conn:
        init(conn);r=row_for(conn,request.case_id,own);check_source(conn,r)
        if r["state"]=="pending_review":return full(conn,r)
        if r["state"]!="open":raise GovernanceError(409,"Case already reviewed.")
        entries=members(conn,r)
        if any(x["job"]["status"] not in {"approved","rejected","failed","cancelled"} for x in entries):
            raise GovernanceError(409,"Finish or review all specialist jobs first.")
        result=synthesis(r,entries)
        conn.execute("UPDATE supervisor_cases SET state='pending_review',snapshot=?,digest=?,updated=? WHERE id=?",
                     (sandbox.canonical(result),snapshot_digest(r,result),jobs.now(),r["id"]))
        return full(conn,row_for(conn,r["id"],own))

def decide(request):
    own=scope("sandbox_review")
    with jobs.db() as conn:
        init(conn);r=row_for(conn,request.case_id,own,True);check_source(conn,r)
        full(conn,r)
        if r["state"]!="pending_review" or r["digest"]!=request.digest:
            raise GovernanceError(409,"Review no longer valid.")
        state="acknowledged" if request.decision=="acknowledge" else "changes_requested"
        conn.execute("UPDATE supervisor_cases SET state=?,reviewer=?,updated=? WHERE id=?",(state,own[1],jobs.now(),r["id"]))
        return full(conn,row_for(conn,r["id"],own,True))
