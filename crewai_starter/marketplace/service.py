"""Immutable operator releases and scoped, atomic installation into the workflow builder."""
from hashlib import sha256
import json
import os
from pathlib import Path
from pydantic import ValidationError
from ..governance.policy import assert_action,read_policy,GovernanceError
from ..platform import store as jobs
from ..workflows import service as workflows
from .contracts import Package,Ref

MAX_RELEASES=200
MAX_INSTALLS=5000
MAX_PACKAGE_BYTES=32*1024


def active():
    mode=os.getenv("STARTER_MARKETPLACE","off")
    if mode not in {"on","off"}:
        raise GovernanceError(503,"Invalid marketplace mode.")
    if mode=="on" and not workflows.active():
        raise GovernanceError(503,"Marketplace requires the governed workflow builder.")
    return mode=="on"


def required():
    if not active():
        raise GovernanceError(404,"Marketplace unavailable.")


def scope():
    required()
    access=assert_action("automation")
    if access is None:
        raise GovernanceError(403,"Marketplace requires a governed principal.")
    return access,workflows.scope()


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS marketplace_releases(
        slug TEXT NOT NULL, version INTEGER NOT NULL, package TEXT NOT NULL, fingerprint TEXT NOT NULL,
        published_at TEXT NOT NULL, retired_at TEXT, PRIMARY KEY(slug,version))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS marketplace_installs(
        tenant TEXT NOT NULL, principal TEXT NOT NULL, revision TEXT NOT NULL, event_id TEXT NOT NULL,
        slug TEXT NOT NULL, version INTEGER NOT NULL, fingerprint TEXT NOT NULL, request_digest TEXT NOT NULL,
        workflow_id TEXT NOT NULL, installed_at TEXT NOT NULL, PRIMARY KEY(tenant,principal,revision,event_id))""")


def _hash(value):
    return sha256(value.encode()).hexdigest()


def _release(conn,slug,version):
    return conn.execute("SELECT * FROM marketplace_releases WHERE slug=? AND version=?",(slug,version)).fetchone()


def _package(row):
    if _hash(row["package"])!=row["fingerprint"]:
        raise GovernanceError(503,"Marketplace release integrity check failed.")
    return Package.model_validate_json(row["package"])


def _public(row,package,access,*,detail=False):
    result={"slug":package.slug,"version":package.version,"title":package.title,"summary":package.summary,
        "category":package.category,"requires_agent":package.requires_agent,"steps_count":len(package.steps),
        "installable":not package.requires_agent or ("generate" in access.capabilities and access.tenant.allow_model_processing),
        "published_at":row["published_at"],"fingerprint":row["fingerprint"]}
    if detail:
        result["steps"]=[s.model_dump(mode="json") for s in package.steps]
    return result


def _visible(package,access):
    a=package.audience
    return (a.all_tenants or access.tenant.id in a.tenants) and (not a.plans or access.tenant.plan.code in a.plans)


def _available(conn,ref,access):
    row=_release(conn,ref.slug,ref.version)
    if not row or row["retired_at"]:
        raise GovernanceError(404,"Marketplace release not found.")
    package=_package(row)
    if not _visible(package,access):
        raise GovernanceError(404,"Marketplace release not found.")
    return row,package


def publish_file(file):
    """Operator only; private workflow records are never a publication source."""
    required()
    try:
        path=Path(file)
        if path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as f:
            raw=f.read(MAX_PACKAGE_BYTES+1)
        if len(raw)>MAX_PACKAGE_BYTES:
            raise ValueError
        package=Package.model_validate_json(raw)
    except (OSError,ValueError):
        raise GovernanceError(422,"Invalid marketplace package.") from None
    policy,_=read_policy()
    if not set(package.audience.tenants)<= {t.id for t in policy.tenants} or not set(package.audience.plans)<= {t.plan.code for t in policy.tenants if t.plan}:
        raise GovernanceError(422,"Unknown marketplace audience grant.")
    payload=package.model_dump_json()
    fingerprint=_hash(payload)
    with jobs.db() as conn:
        init(conn)
        previous=_release(conn,package.slug,package.version)
        if previous:
            _package(previous)
            if previous["fingerprint"]!=fingerprint or previous["retired_at"]:
                raise GovernanceError(409,"Published release cannot be overwritten or reactivated.")
            return {"slug":package.slug,"version":package.version,"fingerprint":fingerprint,"status":"published"}
        latest=conn.execute("SELECT coalesce(max(version),0) FROM marketplace_releases WHERE slug=?",(package.slug,)).fetchone()[0]
        if package.version!=latest+1:
            raise GovernanceError(409,"Marketplace versions must be sequential.")
        if conn.execute("SELECT count(*) FROM marketplace_releases").fetchone()[0]>=MAX_RELEASES:
            raise GovernanceError(429,"Marketplace release capacity reached.")
        conn.execute("INSERT INTO marketplace_releases VALUES(?,?,?,?,?,NULL)",(package.slug,package.version,payload,fingerprint,jobs.now()))
        return {"slug":package.slug,"version":package.version,"fingerprint":fingerprint,"status":"published"}


def retire(slug,version):
    required()
    ref=Ref(slug=slug,version=version)
    with jobs.db() as conn:
        init(conn)
        row=_release(conn,ref.slug,ref.version)
        if not row:
            raise GovernanceError(404,"Marketplace release not found.")
        if not row["retired_at"]:
            conn.execute("UPDATE marketplace_releases SET retired_at=? WHERE slug=? AND version=?",(jobs.now(),ref.slug,ref.version))
        return {"slug":ref.slug,"version":ref.version,"status":"retired"}


def catalog():
    access,_=scope()
    with jobs.db() as conn:
        init(conn)
        results=[]
        for row in conn.execute("SELECT * FROM marketplace_releases WHERE retired_at IS NULL ORDER BY slug,version DESC"):
            package=_package(row)
            if _visible(package,access):
                results.append(_public(row,package,access))
        return {"solutions":results}


def detail(ref):
    access,_=scope()
    with jobs.db() as conn:
        init(conn)
        row,package=_available(conn,ref,access)
        return _public(row,package,access,detail=True)


def _install_result(conn,prior,owner):
    row=workflows._get(conn,prior["workflow_id"],owner)
    return {"slug":prior["slug"],"version":prior["version"],"fingerprint":prior["fingerprint"],
            "installed_at":prior["installed_at"],"workflow":workflows._version(conn,row,1)}


def install(request):
    access,owner=scope()
    # Canonicalize input order for retry identity; no binding data is exposed in the index.
    data=request.model_dump(mode="json")
    data["bindings"]=sorted(data["bindings"],key=lambda b:b["step_id"])
    digest=_hash(json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=False))
    event="mp_"+_hash(request.event_id)[:60]
    with jobs.db() as conn:
        init(conn)
        workflows.init(conn)
        prior=conn.execute("SELECT * FROM marketplace_installs WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*owner,request.event_id)).fetchone()
        if prior:
            if prior["request_digest"]!=digest:
                raise GovernanceError(409,"Installation event ID already used with different inputs.")
            return _install_result(conn,prior,owner)
        row,package=_available(conn,request,access)
        if package.requires_agent and ("generate" not in access.capabilities or not access.tenant.allow_model_processing):
            raise GovernanceError(403,"Agent processing not permitted.")
        try:
            draft=package.compile(request.bindings)
        except (ValidationError,ValueError):
            raise GovernanceError(422,"Invalid installation bindings.") from None
        payload=workflows._payload(draft)
        if conn.execute("SELECT count(*) FROM marketplace_installs").fetchone()[0]>=MAX_INSTALLS:
            raise GovernanceError(429,"Marketplace installation capacity reached.")
        result=workflows.insert_prepared(conn,owner,event,draft,payload,allow_existing=False)
        stamp=jobs.now()
        conn.execute("INSERT INTO marketplace_installs VALUES(?,?,?,?,?,?,?,?,?,?)",
            (*owner,request.event_id,package.slug,package.version,row["fingerprint"],digest,result["workflow_id"],stamp))
        prior=conn.execute("SELECT * FROM marketplace_installs WHERE tenant=? AND principal=? AND revision=? AND event_id=?",(*owner,request.event_id)).fetchone()
        return _install_result(conn,prior,owner)


def installations():
    _,owner=scope()
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("""SELECT slug,version,fingerprint,workflow_id,installed_at FROM marketplace_installs
            WHERE tenant=? AND principal=? AND revision=? ORDER BY installed_at DESC,workflow_id LIMIT 100""",owner)
        return {"installations":[dict(r) for r in rows]}


def preflight():
    required()
    with jobs.db() as conn:
        init(conn)
        for row in conn.execute("SELECT * FROM marketplace_releases"):
            _package(row)
