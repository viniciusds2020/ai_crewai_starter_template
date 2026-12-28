"""Durable private conversation snapshots. Compilation never saves or runs a workflow."""
import json
import os
from uuid import uuid4
from ..governance.policy import GovernanceError, within_action, screen_persisted_text
from ..designer import service as designer
from ..designer.contracts import Describe, PlanJob, Compile as DesignerCompile
from ..designer.intent import Intent
from ..platform import store as jobs
from ..platform.contracts import PlanningDraft
from .contracts import State
from .guide import questions, diff, ready

MAX_CONVERSATIONS=1000
MAX_OWNER=50
MAX_REVISIONS=24

def active():
    mode=os.getenv("STARTER_CONVERSATION_STUDIO","off")
    if mode not in {"on","off"}:raise GovernanceError(503,"Invalid conversation studio mode.")
    if mode=="on" and not designer.active():raise GovernanceError(503,"Conversation studio requires workflow designer.")
    return mode=="on"

def scope(action="automation"):
    if not active():raise GovernanceError(404,"Conversation studio unavailable.")
    return designer.scope(action)

def preflight():
    if not active():raise GovernanceError(503,"Conversation studio not enabled.")

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS conversations(
        id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, policy_revision TEXT NOT NULL,
        event_id TEXT NOT NULL, initial_description TEXT NOT NULL, revision INTEGER NOT NULL,
        created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(tenant,principal,policy_revision,event_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS conversation_turns(
        conversation_id TEXT NOT NULL, revision INTEGER NOT NULL, event_id TEXT NOT NULL,
        command TEXT NOT NULL, state TEXT NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(conversation_id,revision), UNIQUE(conversation_id,event_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS conversation_plans(
        conversation_id TEXT NOT NULL, revision INTEGER NOT NULL, job_id TEXT NOT NULL UNIQUE,
        PRIMARY KEY(conversation_id,revision))""")

def _owner(access):
    return designer.owner(access)

def _get(conn,id_,owner):
    row=conn.execute("SELECT * FROM conversations WHERE id=? AND tenant=? AND principal=? AND policy_revision=?",(id_,*owner)).fetchone()
    if row is None:raise GovernanceError(404,"Conversation not found.")
    return row

def _turn(conn,id_,revision):
    return conn.execute("SELECT * FROM conversation_turns WHERE conversation_id=? AND revision=?",(id_,revision)).fetchone()

def _state(conn,row):
    return State.model_validate_json(_turn(conn,row["id"],row["revision"])["state"])

def _require_current(row,revision):
    if row["revision"]!=revision:raise GovernanceError(409,"Conversation revision changed. Refresh before editing.")

def _plan(conn,row):
    return conn.execute("SELECT job_id FROM conversation_plans WHERE conversation_id=? AND revision=?",(row["id"],row["revision"])).fetchone()

def _proposal(description):
    screen_persisted_text(description)
    intent=Intent.model_validate(designer.preview(Describe(description=description))["intent"])
    return State(description=description,intent=intent)

def _summary(row,state):
    return {"conversation_id":row["id"],"revision":row["revision"],"title":state.intent.title,
            "updated_at":row["updated"],"status":"ready" if ready(state) else "draft"}

def _detail(conn,row,owner,access):
    state=_state(conn,row)
    prior=_turn(conn,row["id"],row["revision"]-1)
    history=[]
    for turn in conn.execute("SELECT * FROM conversation_turns WHERE conversation_id=? ORDER BY revision",(row["id"],)):
        command=json.loads(turn["command"])
        snapshot=State.model_validate_json(turn["state"])
        history.append({"revision":turn["revision"],"action":command["action"],"message":command.get("message"),
                        "checkpoint":command.get("checkpoint"),"title":snapshot.intent.title,
                        "rule":snapshot.intent.rule,"agent_template":snapshot.intent.agent_template,
                        "blockers":list(snapshot.intent.blockers),"created_at":turn["created"]})
    plan=_plan(conn,row)
    job=None
    can_plan="generate" in access.capabilities and access.tenant.allow_model_processing
    if plan and can_plan:
        job=jobs._status(jobs._get(conn,plan["job_id"],owner)).model_dump(mode="json")
    return {**_summary(row,state),"state":state.model_dump(mode="json"),
            "questions":questions(state),"diff":diff(State.model_validate_json(prior["state"]) if prior else None,state),
            "history":history,"planning_job":job,"can_plan":can_plan,
            "execution":"not_started"}

def create(request):
    access=scope()
    owner=_owner(access)
    state=_proposal(request.description)
    with jobs.db() as conn:
        init(conn)
        row=conn.execute("SELECT * FROM conversations WHERE tenant=? AND principal=? AND policy_revision=? AND event_id=?",(*owner,request.event_id)).fetchone()
        if row:
            if row["initial_description"]!=request.description:raise GovernanceError(409,"Conversation event already used.")
            return _detail(conn,row,owner,access)
        if conn.execute("SELECT count(*) FROM conversations").fetchone()[0]>=MAX_CONVERSATIONS or conn.execute(
            "SELECT count(*) FROM conversations WHERE tenant=? AND principal=? AND policy_revision=?",owner).fetchone()[0]>=MAX_OWNER:
            raise GovernanceError(429,"Conversation capacity reached.")
        id_=uuid4().hex
        stamp=jobs.now()
        conn.execute("INSERT INTO conversations VALUES(?,?,?,?,?,?,?,?,?)",(id_,*owner,request.event_id,request.description,1,stamp,stamp))
        conn.execute("INSERT INTO conversation_turns VALUES(?,?,?,?,?,?)",(id_,1,request.event_id,json.dumps({"action":"create","message":request.description}),state.model_dump_json(),stamp))
        return _detail(conn,_get(conn,id_,owner),owner,access)

def list_conversations():
    access=scope()
    owner=_owner(access)
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("SELECT * FROM conversations WHERE tenant=? AND principal=? AND policy_revision=? ORDER BY updated DESC,id LIMIT ?",(*owner,MAX_OWNER)).fetchall()
        return {"conversations":[_summary(row,_state(conn,row)) for row in rows]}

def detail(request):
    access=scope()
    owner=_owner(access)
    with jobs.db() as conn:
        init(conn)
        return _detail(conn,_get(conn,request.conversation_id,owner),owner,access)

def turn(request):
    access=scope()
    owner=_owner(access)
    command=request.model_dump_json()
    if request.message:screen_persisted_text(request.message)
    with jobs.db() as conn:
        init(conn)
        row=_get(conn,request.conversation_id,owner)
        existing=conn.execute("SELECT command FROM conversation_turns WHERE conversation_id=? AND event_id=?",(row["id"],request.event_id)).fetchone()
        if existing:
            if existing["command"]!=command:raise GovernanceError(409,"Conversation event already used.")
            return _detail(conn,row,owner,access)
        _require_current(row,request.expected_revision)
        if row["revision"]>=MAX_REVISIONS:raise GovernanceError(429,"Conversation revision limit reached.")
        previous=_state(conn,row)
        if request.action in ("append","replace"):
            text=previous.description+"\n"+request.message if request.action=="append" else request.message
            if len(text)>500:raise GovernanceError(422,"Replace with a concise description within 500 characters.")
            state=_proposal(text)
        elif request.action=="confirm":
            pending=questions(previous)
            if not pending or pending[0]["checkpoint"] is None or pending[0]["checkpoint"]!=request.checkpoint:
                raise GovernanceError(422,"Confirm the next applicable checkpoint.")
            state=previous.model_copy(update={"confirmed":(*previous.confirmed,request.checkpoint)})
        else:
            # Only the exact paid planning job for this revision can be adopted.
            with within_action("generate"):
                if _owner(scope("generate"))!=owner:raise GovernanceError(403,"Planning authorization changed.")
                plan=_plan(conn,row)
                if not plan:raise GovernanceError(409,"No planning job for this revision.")
                job=jobs._get(conn,plan["job_id"],owner)
                if job["template"]!="workflow_design" or job["status"]!="approved" or not job["draft"]:
                    raise GovernanceError(409,"Approve the planning proposal first.")
                result=PlanningDraft.model_validate_json(job["draft"])
            screen_persisted_text(result.proposal.model_dump_json())
            state=State(description=previous.description,intent=result.proposal,source_job=result.job_id)
        revision=row["revision"]+1
        stamp=jobs.now()
        conn.execute("INSERT INTO conversation_turns VALUES(?,?,?,?,?,?)",(row["id"],revision,request.event_id,command,state.model_dump_json(),stamp))
        conn.execute("UPDATE conversations SET revision=?,updated=? WHERE id=?",(revision,stamp,row["id"]))
        return _detail(conn,_get(conn,row["id"],owner),owner,access)

def plan(request):
    access=scope("generate")
    owner=_owner(access)
    with jobs.db() as conn:
        init(conn)
        row=_get(conn,request.conversation_id,owner)
        _require_current(row,request.expected_revision)
        if row["revision"]>=MAX_REVISIONS:raise GovernanceError(429,"Conversation revision limit reached.")
        prior=_plan(conn,row)
        if prior:return jobs._status(jobs._get(conn,prior["job_id"],owner))
        state=_state(conn,row)
        # Admission, idempotency, and revision binding commit in the same transaction.
        job=designer.queue_in(conn,PlanJob(description=state.description,event_id=f"conversation-{row['id']}-{row['revision']}"),access)
        conn.execute("INSERT INTO conversation_plans VALUES(?,?,?)",(row["id"],row["revision"],job.job_id))
        return job

def compile_current(request):
    access=scope()
    owner=_owner(access)
    with jobs.db() as conn:
        init(conn)
        row=_get(conn,request.conversation_id,owner)
        _require_current(row,request.expected_revision)
        state=_state(conn,row)
        if not ready(state):raise GovernanceError(422,"Clarify and confirm all checkpoints first.")
    source={"planning_job_id":state.source_job} if state.source_job else {"description":state.description}
    result=designer.compile_intent(DesignerCompile(**source,intent=state.intent,automation=request.automation,agent_topic=request.agent_topic,agent=request.agent))
    with jobs.db() as conn:
        _require_current(_get(conn,request.conversation_id,owner),request.expected_revision)
    return {**result,"conversation_id":request.conversation_id,"revision":request.expected_revision}
