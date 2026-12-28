"""Use existing integration admission/approval/worker; never dispatch or call a model here."""
import json
import os
from datetime import datetime,timezone
from uuid import uuid4
from pydantic import ValidationError
from ..governance.policy import screen_persisted_text,read_policy
from ..integrations import store
from ..integrations.contracts import Proposal
from ..platform import store as jobs
from .contracts import Mapping,FIELDS

MAX_MAPPINGS=1000
MAX_OWNER=50
MAX_VERSIONS=20
MAX_DRY_RUNS=2500
TTL=1800

def active():
    mode=os.getenv("STARTER_INTEGRATION_STUDIO","off")
    if mode not in {"on","off"}:raise store.IntegrationError(503,"Invalid integration studio mode.")
    if mode=="on" and not store.active():raise store.IntegrationError(503,"Integration studio requires integrations.")
    return mode=="on"

def scope():
    if not active():raise store.IntegrationError(404,"Integration studio unavailable.")
    return store.access("integration_request")

def preflight():
    if not active():raise store.IntegrationError(503,"Integration studio unavailable.")

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS integration_mappings(
        id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, revision TEXT NOT NULL,
        event_id TEXT NOT NULL, version INTEGER NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,
        UNIQUE(tenant,principal,revision,event_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS integration_mapping_versions(
        mapping_id TEXT NOT NULL, version INTEGER NOT NULL, event_id TEXT NOT NULL,
        spec TEXT NOT NULL, expected_version INTEGER NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(mapping_id,version), UNIQUE(mapping_id,event_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS integration_dry_runs(
        id TEXT PRIMARY KEY, mapping_id TEXT NOT NULL, version INTEGER NOT NULL, event_id TEXT NOT NULL,
        digest TEXT NOT NULL, expires INTEGER NOT NULL, request_id TEXT,
        UNIQUE(mapping_id,version,event_id))""")

def owner(a):
    return a.tenant.id,a.principal.id,a.revision

def get(conn,a,id_):
    r=conn.execute("SELECT * FROM integration_mappings WHERE id=? AND tenant=? AND principal=? AND revision=?",(id_,*owner(a))).fetchone()
    if not r:raise store.IntegrationError(404,"Mapping not found.")
    return r

def version(conn,row,n=None):
    r=conn.execute("SELECT * FROM integration_mapping_versions WHERE mapping_id=? AND version=?",(row["id"],n or row["version"])).fetchone()
    if not r:raise store.IntegrationError(404,"Mapping version not found.")
    return r

def spec(row):
    return Mapping.model_validate_json(row["spec"])

def validate(a,mapping):
    screen_persisted_text(mapping.title,*mapping.fields.values())
    target=store.grant(a,mapping.destination)
    if target.kind!=mapping.kind:raise store.IntegrationError(422,"Mapping kind mismatch.")
    return target

def result_schema(kind):
    if kind=="odoo_order_count":return {"count":"integer"}
    if kind=="slack_webhook":return {"delivered":"boolean"}
    return {"external_id":"string"}

def catalog():
    a=scope()
    return {"connectors":[{"target":d.preview(),"fields":list(FIELDS[d.kind]),"result_schema":result_schema(d.kind),
                           "effect":"read" if d.kind=="odoo_order_count" else "external_write",
                           "requires_independent_review":True} for d in a.tenant.integrations if a.principal.id in d.requesters]}

def summary(conn,a,row):
    m=spec(version(conn,row))
    target=validate(a,m)
    return {"mapping_id":row["id"],"version":row["version"],"mapping":m.model_dump(mode="json"),
            "target":target.preview(),"updated_at":row["updated"]}

def detail(request):
    a=scope()
    with store.db() as conn:
        init(conn)
        r=get(conn,a,request.mapping_id)
        return summary(conn,a,r)

def list_mappings():
    a=scope()
    with store.db() as conn:
        init(conn)
        rows=conn.execute("SELECT * FROM integration_mappings WHERE tenant=? AND principal=? AND revision=? ORDER BY updated DESC,id",owner(a)).fetchall()
        return {"mappings":[summary(conn,a,r) for r in rows]}

def create(request):
    a=scope()
    validate(a,request.mapping)
    body=store.canonical(request.mapping.model_dump(mode="json"))
    with store.db() as conn:
        init(conn)
        existing=conn.execute("SELECT * FROM integration_mappings WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*owner(a),request.event_id)).fetchone()
        if existing:
            if version(conn,existing,1)["spec"]!=body:raise store.IntegrationError(409,"Mapping event already used.")
            return summary(conn,a,existing)
        if conn.execute("SELECT count(*) FROM integration_mappings").fetchone()[0]>=MAX_MAPPINGS or conn.execute("SELECT count(*) FROM integration_mappings WHERE tenant=? AND principal=? AND revision=?",owner(a)).fetchone()[0]>=MAX_OWNER:
            raise store.IntegrationError(429,"Mapping capacity reached.")
        id_=uuid4().hex
        now=jobs.now()
        conn.execute("INSERT INTO integration_mappings VALUES(?,?,?,?,?,?,?,?)",(id_,*owner(a),request.event_id,1,now,now))
        conn.execute("INSERT INTO integration_mapping_versions VALUES(?,?,?,?,?,?)",(id_,1,request.event_id,body,0,now))
        return summary(conn,a,get(conn,a,id_))

def update(request):
    a=scope()
    validate(a,request.mapping)
    body=store.canonical(request.mapping.model_dump(mode="json"))
    with store.db() as conn:
        init(conn)
        row=get(conn,a,request.mapping_id)
        prior=conn.execute("SELECT * FROM integration_mapping_versions WHERE mapping_id=? AND event_id=?",(row["id"],request.event_id)).fetchone()
        if prior:
            if (prior["spec"],prior["expected_version"])!=(body,request.expected_version):raise store.IntegrationError(409,"Mapping event already used.")
            return summary(conn,a,row)
        if request.expected_version!=row["version"]:raise store.IntegrationError(409,"Mapping version changed.")
        if row["version"]>=MAX_VERSIONS:raise store.IntegrationError(429,"Mapping version limit reached.")
        n=row["version"]+1
        stamp=jobs.now()
        conn.execute("INSERT INTO integration_mapping_versions VALUES(?,?,?,?,?,?)",(row["id"],n,request.event_id,body,row["version"],stamp))
        conn.execute("UPDATE integration_mappings SET version=?,updated=? WHERE id=?",(n,stamp,row["id"]))
        return summary(conn,a,get(conn,a,row["id"]))

def mapped(a,mapping,inputs,event):
    target=validate(a,mapping)
    if set(inputs)!=set(mapping.fields.values()):
        raise store.IntegrationError(422,"Provide exactly the mapped input fields.")
    screen_persisted_text(*inputs.values())
    payload={k:inputs[v] for k,v in mapping.fields.items()}
    if "due_at" in payload:
        try:
            due=datetime.fromisoformat(payload["due_at"].replace("Z","+00:00"))
            if due.tzinfo is None:raise ValueError()
        except ValueError:raise store.IntegrationError(422,"Use an ISO timestamp with timezone.") from None
    try:proposal=Proposal.model_validate({"event_id":event,"destination":mapping.destination,"payload":{"kind":mapping.kind,**payload}})
    except ValidationError:raise store.IntegrationError(422,"Mapped input does not match the connector contract.") from None
    policy,rev=read_policy()
    if rev!=a.revision:raise store.IntegrationError(409,"Integration policy changed.")
    token=store.config_token(target,policy)
    if any(token in value or "https://hooks.slack.com/services/" in value for value in inputs.values()):raise store.IntegrationError(403,"Sensitive input blocked.")
    credential_hash=store.fingerprint(token)
    digest=store.fingerprint(store.canonical([owner(a),mapping.model_dump(mode="json"),proposal.model_dump(mode="json"),target.preview(),credential_hash]))
    return proposal,target,digest,credential_hash

def dry_run(request):
    a=scope()
    now=int(datetime.now(timezone.utc).timestamp())
    with store.db() as conn:
        init(conn)
        row=get(conn,a,request.mapping_id)
        m=spec(version(conn,row,request.version))
        prior=conn.execute("SELECT * FROM integration_dry_runs WHERE mapping_id=? AND version=? AND event_id=?",(row["id"],request.version,request.event_id)).fetchone()
        id_=prior["id"] if prior else uuid4().hex
        proposal,target,digest,_=mapped(a,m,request.inputs,"studio-"+id_)
        if prior:
            if prior["digest"]!=digest:raise store.IntegrationError(409,"Dry-run event already used.")
            if prior["expires"]<=now and not prior["request_id"]:raise store.IntegrationError(409,"Dry-run expired; use a new event.")
            expiry=prior["expires"]
        else:
            conn.execute("DELETE FROM integration_dry_runs WHERE expires<=? AND request_id IS NULL",(now,))
            if conn.execute("SELECT count(*) FROM integration_dry_runs").fetchone()[0]>=MAX_DRY_RUNS:raise store.IntegrationError(429,"Dry-run capacity reached.")
            expiry=now+TTL
            conn.execute("INSERT INTO integration_dry_runs VALUES(?,?,?,?,?,?,NULL)",(id_,row["id"],request.version,request.event_id,digest,expiry))
        return {"dry_run_id":id_,"mapping_id":row["id"],"version":request.version,"target":target.preview(),
                "payload":proposal.payload.model_dump(mode="json"),"result_schema":result_schema(m.kind),
                "expires_at":datetime.fromtimestamp(expiry,timezone.utc).isoformat(),
                "execution":"not_started","external_calls":0,"llm_calls":0}

def submit(request):
    a=scope()
    now=int(datetime.now(timezone.utc).timestamp())
    with store.db() as conn:
        init(conn)
        dry=conn.execute("SELECT * FROM integration_dry_runs WHERE id=?",(request.dry_run_id,)).fetchone()
        if not dry:raise store.IntegrationError(404,"Dry-run not found.")
        row=get(conn,a,dry["mapping_id"])
        m=spec(version(conn,row,dry["version"]))
        proposal,_,digest,credential_hash=mapped(a,m,request.inputs,"studio-"+dry["id"])
        if digest!=dry["digest"]:raise store.IntegrationError(409,"Inputs or destination changed; perform a new dry-run.")
        if dry["request_id"]:
            return store.summary(store.owned(conn,a,dry["request_id"]))
        if dry["expires"]<=now:raise store.IntegrationError(409,"Dry-run expired.")
        result=store.submit_in(conn,a,proposal,expected_credential_hash=credential_hash)
        conn.execute("UPDATE integration_dry_runs SET request_id=? WHERE id=?",(result["request_id"],dry["id"]))
        return result
