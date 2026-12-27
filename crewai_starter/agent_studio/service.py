"""Immutable private agent versions; queue admissions remain native and metered."""
import os
from uuid import uuid4
from ..governance.policy import enabled,saas_enabled,assert_action,screen_model,GovernanceError
from ..platform import store as jobs
from ..platform.contracts import JobRequest,TEMPLATES
from .contracts import AgentSpec,AgentRef

MAX_AGENTS=500
MAX_OWNER=30
MAX_VERSIONS=20
MAX_TESTS=5000

def active():
    mode=os.getenv("STARTER_AGENT_STUDIO","off")
    if mode not in {"on","off"}:
        raise GovernanceError(503,"Invalid agent studio mode.")
    if mode=="on" and (not enabled() or not saas_enabled()):
        raise GovernanceError(503,"Agent studio requires enforced SaaS governance.")
    return mode=="on"

def scope():
    if not active():
        raise GovernanceError(404,"Agent studio unavailable.")
    access=assert_action("generate","automation")
    if not access or "generate" not in access.capabilities or not access.tenant.allow_model_processing:
        raise GovernanceError(403,"Agent configuration forbidden.")
    return access.tenant.id,access.principal.id,access.revision

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS studio_agents (
        id TEXT PRIMARY KEY,tenant TEXT NOT NULL,principal TEXT NOT NULL,revision TEXT NOT NULL,
        event_id TEXT NOT NULL,title TEXT NOT NULL,latest INTEGER NOT NULL,created TEXT NOT NULL,updated TEXT NOT NULL,
        UNIQUE(tenant,principal,revision,event_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS studio_agent_versions (
        agent_id TEXT NOT NULL,version INTEGER NOT NULL,spec TEXT NOT NULL,published TEXT,
        PRIMARY KEY(agent_id,version))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS studio_agent_tests (
        agent_id TEXT NOT NULL,version INTEGER NOT NULL,event_id TEXT NOT NULL,topic TEXT NOT NULL,job_id TEXT NOT NULL,
        PRIMARY KEY(agent_id,version,event_id))""")

def preflight():
    if not active():
        raise GovernanceError(503,"Agent studio not enabled.")
    with jobs.db() as conn:
        init(conn)

def validate(spec):
    scope()
    if spec.template not in TEMPLATES:
        raise GovernanceError(422,"Unknown native job template.")
    screen_model(spec.model_dump_json(),*spec.model_dump().values())
    return {"valid":True,"execution":"not_started","template":spec.template}

def _row(conn,agent_id,owner):
    row=conn.execute("SELECT * FROM studio_agents WHERE id=? AND tenant=? AND principal=? AND revision=?",(agent_id,*owner)).fetchone()
    if row is None:
        raise GovernanceError(404,"Agent not found.")
    return row

def _version(conn,row,version):
    item=conn.execute("SELECT * FROM studio_agent_versions WHERE agent_id=? AND version=?",(row["id"],version)).fetchone()
    if item is None:
        raise GovernanceError(404,"Agent version not found.")
    return item

def _summary(conn,row):
    item=conn.execute("SELECT version,spec FROM studio_agent_versions WHERE agent_id=? AND published IS NOT NULL ORDER BY version DESC LIMIT 1",(row["id"],)).fetchone()
    return {"agent_id":row["id"],"title":row["title"],"latest_version":row["latest"],"updated_at":row["updated"],
            "published_version":item["version"] if item else None,
            "published_title":AgentSpec.model_validate_json(item["spec"]).title if item else None,
            "published_template":AgentSpec.model_validate_json(item["spec"]).template if item else None}

def _detail(conn,row,version=None):
    item=_version(conn,row,version or row["latest"])
    versions=[{"version":v["version"],"published":v["published"] is not None}
              for v in conn.execute("SELECT version,published FROM studio_agent_versions WHERE agent_id=? ORDER BY version DESC",(row["id"],))]
    tests=[{"version":r["version"],"job_id":r["job_id"]} for r in conn.execute(
        "SELECT version,job_id FROM studio_agent_tests WHERE agent_id=? ORDER BY rowid DESC LIMIT 25",(row["id"],))]
    return {**_summary(conn,row),"version":item["version"],"published":item["published"] is not None,
            "spec":AgentSpec.model_validate_json(item["spec"]).model_dump(),"versions":versions,"tests":tests}

def list_agents():
    owner=scope()
    with jobs.db() as conn:
        init(conn)
        return {"agents":[_summary(conn,r) for r in conn.execute(
            "SELECT * FROM studio_agents WHERE tenant=? AND principal=? AND revision=? ORDER BY updated DESC,id LIMIT ?",(*owner,MAX_OWNER))]}

def detail(request):
    owner=scope()
    with jobs.db() as conn:
        init(conn)
        return _detail(conn,_row(conn,request.agent_id,owner),request.version)

def create(request):
    owner=scope()
    validate(request.spec)
    payload=request.spec.model_dump_json()
    with jobs.db() as conn:
        init(conn)
        old=conn.execute("SELECT * FROM studio_agents WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*owner,request.event_id)).fetchone()
        if old:
            if _version(conn,old,1)["spec"]!=payload:
                raise GovernanceError(409,"Agent event already used.")
            return _detail(conn,old,1)
        if conn.execute("SELECT count(*) FROM studio_agents").fetchone()[0]>=MAX_AGENTS or conn.execute(
            "SELECT count(*) FROM studio_agents WHERE tenant=? AND principal=? AND revision=?",owner).fetchone()[0]>=MAX_OWNER:
            raise GovernanceError(429,"Agent capacity reached.")
        id_=uuid4().hex
        stamp=jobs.now()
        conn.execute("INSERT INTO studio_agents VALUES(?,?,?,?,?,?,1,?,?)",(id_,*owner,request.event_id,request.spec.title,stamp,stamp))
        conn.execute("INSERT INTO studio_agent_versions VALUES(?,1,?,NULL)",(id_,payload))
        return _detail(conn,_row(conn,id_,owner))

def update(request):
    owner=scope()
    validate(request.spec)
    payload=request.spec.model_dump_json()
    with jobs.db() as conn:
        init(conn)
        row=_row(conn,request.agent_id,owner)
        latest=row["latest"]
        if _version(conn,row,latest)["spec"]==payload and request.expected_version in {latest,latest-1}:
            return _detail(conn,row,latest)
        if request.expected_version!=latest:
            raise GovernanceError(409,"Agent version changed.")
        if latest>=MAX_VERSIONS:
            raise GovernanceError(429,"Agent version capacity reached.")
        conn.execute("INSERT INTO studio_agent_versions VALUES(?,?,?,NULL)",(row["id"],latest+1,payload))
        conn.execute("UPDATE studio_agents SET latest=?,title=?,updated=? WHERE id=?",(latest+1,request.spec.title,jobs.now(),row["id"]))
        return _detail(conn,_row(conn,row["id"],owner))

def publish(request):
    owner=scope()
    with jobs.db() as conn:
        init(conn)
        row=_row(conn,request.agent_id,owner)
        item=_version(conn,row,request.version)
        validate(AgentSpec.model_validate_json(item["spec"]))
        # Explicit owner approval; repeat is idempotent. No inference.
        conn.execute("UPDATE studio_agent_versions SET published=coalesce(published,?) WHERE agent_id=? AND version=?",
                     (jobs.now(),row["id"],request.version))
        return _detail(conn,row,request.version)

def resolve(conn,ref,template,owner,*,allow_draft=False):
    if scope()!=owner:
        raise GovernanceError(403,"Agent authorization changed.")
    init(conn)
    item=_version(conn,_row(conn,ref.agent_id,owner),ref.version)
    if item["published"] is None and not allow_draft:
        raise GovernanceError(409,"Publish this exact agent version before using it.")
    spec=AgentSpec.model_validate_json(item["spec"])
    validate(spec)
    if spec.template!=template:
        raise GovernanceError(422,"Agent native template mismatch.")
    return spec

def check_process(conn,request,owner):
    for step in request.steps:
        job=getattr(step,"job",None)
        if job and job.agent:
            resolve(conn,job.agent,job.template,owner)

def test_run(request):
    owner=scope()
    screen_model(request.topic)
    ref=AgentRef(agent_id=request.agent_id,version=request.version)
    with jobs.db() as conn:
        init(conn)
        item=_version(conn,_row(conn,ref.agent_id,owner),ref.version)
        spec=AgentSpec.model_validate_json(item["spec"])
        job=JobRequest(template=spec.template,topic=request.topic,agent=ref)
        prior=conn.execute("SELECT topic,job_id FROM studio_agent_tests WHERE agent_id=? AND version=? AND event_id=?",(ref.agent_id,ref.version,request.event_id)).fetchone()
        if prior:
            if prior["topic"]!=request.topic:
                raise GovernanceError(409,"Test event already used.")
            return jobs._status(jobs._get(conn,prior["job_id"],owner))
        if conn.execute("SELECT count(*) FROM studio_agent_tests").fetchone()[0]>=MAX_TESTS:
            raise GovernanceError(429,"Agent test capacity reached.")
        checked,route=jobs.prepare_submission(job)
        if checked!=owner:
            raise GovernanceError(403,"Agent authorization changed.")
        result=jobs.insert_prepared(conn,job,owner,route,allow_agent_draft=True)
        conn.execute("INSERT INTO studio_agent_tests VALUES(?,?,?,?,?)",(ref.agent_id,ref.version,request.event_id,request.topic,result.job_id))
        return result

def for_worker(request,row):
    owner=(row["tenant"],row["principal"],row["revision"])
    with jobs.db() as conn:
        init(conn)
        # Only the atomic studio test endpoint can authorize an unpublished version.
        test=conn.execute("SELECT 1 FROM studio_agent_tests WHERE agent_id=? AND version=? AND job_id=?",
                          (request.agent.agent_id,request.agent.version,row["id"])).fetchone()
        return resolve(conn,request.agent,request.template,owner,allow_draft=test is not None)
