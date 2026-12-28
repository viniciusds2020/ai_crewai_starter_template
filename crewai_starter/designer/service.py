"""Preview and compile native workflow drafts, plus metered AI proposal admission."""
import os
from ..governance.policy import enabled,saas_enabled,assert_action,screen_model,GovernanceError,within_action
from ..platform import store as jobs
from ..platform.contracts import JobRequest,PlanningDraft
from ..workflows import service as workflows
from ..workflows.contracts import Draft
from ..settings import ConfigurationError
from .rules import propose
from .contracts import Describe

MAX_REQUESTS=5000

def active():
    mode=os.getenv("STARTER_WORKFLOW_DESIGNER","off")
    if mode not in {"on","off"}:raise GovernanceError(503,"Invalid workflow designer mode.")
    if mode=="on" and (not enabled() or not saas_enabled() or not workflows.active()):
        raise GovernanceError(503,"Workflow designer requires enforced SaaS and workflow builder.")
    return mode=="on"

def scope(action):
    if not active():raise GovernanceError(404,"Workflow designer unavailable.")
    a=assert_action(action)
    if not a or "automation" not in a.capabilities:raise GovernanceError(403,"Workflow design forbidden.")
    if action=="generate" and ("generate" not in a.capabilities or not a.tenant.allow_model_processing):
        raise GovernanceError(403,"AI planning forbidden.")
    return a

def owner(a):
    return a.tenant.id,a.principal.id,a.revision

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS designer_requests(
        tenant TEXT NOT NULL,principal TEXT NOT NULL,revision TEXT NOT NULL,event_id TEXT NOT NULL,
        description TEXT NOT NULL,job_id TEXT NOT NULL UNIQUE,
        PRIMARY KEY(tenant,principal,revision,event_id))""")

def preflight():
    if not active():raise GovernanceError(503,"Workflow designer not enabled.")
    # Schema provisioning belongs to ops init; preflight checks configuration here.

def preview(request):
    a=scope("automation")
    # Local rules never send the input to a model. Keep text out of storage.
    if a.tenant.allow_model_processing:screen_model(request.description)
    intent=propose(request.description,"generate" in a.capabilities and a.tenant.allow_model_processing)
    return {"intent":intent.model_dump(mode="json"),"method":"rules","execution":"not_started","llm_calls":0}

def queue(request):
    a=scope("generate")
    if request.event_id.startswith("conversation-"):
        raise GovernanceError(422,"Reserved planning event.")
    with jobs.db() as conn:
        return queue_in(conn,request,a)

def queue_in(conn,request,a):
    """Trusted, atomic composition with a conversation revision; not a public endpoint."""
    own=owner(scope("generate"))
    if owner(a)!=own:raise GovernanceError(403,"Planner authorization changed.")
    screen_model(request.description)
    job=JobRequest(template="workflow_design",topic=request.description)
    init(conn)
    prior=conn.execute("SELECT description,job_id FROM designer_requests WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*own,request.event_id)).fetchone()
    if prior:
        if prior["description"]!=request.description:raise GovernanceError(409,"Planning event already used.")
        return jobs._status(jobs._get(conn,prior["job_id"],own))
    if conn.execute("SELECT count(*) FROM designer_requests").fetchone()[0]>=MAX_REQUESTS:
        raise GovernanceError(429,"Planning request capacity reached.")
    try:checked,route=jobs.prepare_submission(job,allow_designer=True)
    except GovernanceError:raise
    except ConfigurationError:raise GovernanceError(503,"Model gateway not configured.") from None
    if checked!=own:raise GovernanceError(403,"Planner authorization changed.")
    admitted=jobs.insert_prepared(conn,job,own,route,allow_designer=True)
    conn.execute("INSERT INTO designer_requests VALUES(?,?,?,?,?,?)",(*own,request.event_id,request.description,admitted.job_id))
    return admitted

def assert_worker(row):
    own=owner(scope("generate"))
    if own!=(row["tenant"],row["principal"],row["revision"]):
        raise GovernanceError(403,"Planning authorization changed.")
    with jobs.db() as conn:
        init(conn)
        if not conn.execute("SELECT 1 FROM designer_requests WHERE tenant=? AND principal=? AND revision=? AND job_id=?",(*own,row["id"])).fetchone():
            raise GovernanceError(403,"Planning admission missing.")

def compile_intent(request):
    a=scope("automation")
    intent=request.intent
    if request.planning_job_id:
        with within_action('generate'):
            scope('generate')
            result=jobs.draft(request.planning_job_id,approved=True)
        if not isinstance(result,PlanningDraft) or result.proposal!=intent:raise GovernanceError(422,'Approved planning proposal required.')
    elif preview(Describe(description=request.description))['intent']!=intent.model_dump(mode='json'):
        raise GovernanceError(422,'Proposal does not match the description.')
    if intent.blockers or not intent.rule:raise GovernanceError(422,"Clarify unsupported or ambiguous requirements first.")
    if request.automation.batch.workflow!=intent.rule:raise GovernanceError(422,"Automation rule does not match the proposal.")
    template=intent.agent_template
    if template:
        if "generate" not in a.capabilities or not a.tenant.allow_model_processing:raise GovernanceError(403,"Agent execution forbidden.")
        if not request.agent_topic:raise GovernanceError(422,"Explicit agent topic required.")
        screen_model(request.agent_topic)
    elif request.agent or request.agent_topic:raise GovernanceError(422,"Agent bindings require an advisory step.")
    steps=[{"kind":"automation","id":"intake","automation":request.automation.model_dump(mode="json"),"next":"decision"},
           {"kind":"branch","id":"decision","source":"intake","predicate":"all_ready","if_true":"agent" if template else "done","if_false":"review"}]
    if template:
        job={"template":template,"topic":request.agent_topic}
        if request.agent:job["agent"]=request.agent.model_dump()
        steps.append({"kind":"agent","id":"agent","job":job,"next":"review"})
    steps.extend([{"kind":"approval","id":"review","next":"done"},{"kind":"end","id":"done"}])
    # A model cannot control edges, tools, records or approval policy.
    try:draft=Draft.model_validate({"title":intent.title,"steps":steps})
    except ValueError:raise GovernanceError(422,"Invalid workflow draft.") from None
    validation=workflows.validate(draft)
    return {"draft":draft.model_dump(mode="json"),"validation":validation,"execution":"not_started"}
