"""ACL-scoped managed knowledge, bounded versions, and local retrieval diagnostics."""
from collections import Counter
import csv
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path

from ..governance.policy import enabled,saas_enabled,assert_action,document_allowed,screen_model,GovernanceError
from ..governance.knowledge_service import KnowledgeRequest,query_knowledge
from ..platform import store as jobs
from ..settings import ConfigurationError
from ..chunking import Chunk,build_chunks
from ..advanced_retrieval import RetrievalOptions,build_units
from .parser import slot_parts,parse

MAX_VERSIONS=20
MAX_SLOTS=256
MAX_OWNER_SLOTS=32
MAX_PUBLISHED=16
MAX_PUBLISHED_CHUNKS=1024
MAX_TOTAL_BYTES=64*1024*1024

def active():
    mode=os.getenv("STARTER_KNOWLEDGE_STUDIO","off")
    if mode not in {"on","off"}:raise GovernanceError(503,"Invalid knowledge studio mode.")
    if mode=="on" and (not enabled() or not saas_enabled()):
        raise GovernanceError(503,"Knowledge studio requires enforced SaaS governance.")
    return mode=="on"

def scope(action):
    if not active():raise GovernanceError(404,"Knowledge studio unavailable.")
    access=assert_action(action)
    if access is None:raise GovernanceError(403,"Governed knowledge required.")
    return access

def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS studio_knowledge_docs(
        tenant TEXT NOT NULL,resource TEXT NOT NULL,latest INTEGER NOT NULL,published INTEGER,
        PRIMARY KEY(tenant,resource))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS studio_knowledge_versions(
        tenant TEXT NOT NULL,resource TEXT NOT NULL,version INTEGER NOT NULL,digest TEXT NOT NULL,
        chunks TEXT NOT NULL,chunk_count INTEGER NOT NULL,created TEXT NOT NULL,principal TEXT NOT NULL,revision TEXT NOT NULL,
        PRIMARY KEY(tenant,resource,version))""")

def preflight():
    if not active():raise GovernanceError(503,"Knowledge studio not enabled.")
    with jobs.db() as conn:init(conn)

def _grants(access):
    return [g for g in access.tenant.documents if "knowledge_manager" in g.roles
            and (not g.principals or access.principal.id in g.principals)
            and g.classification in {"public","internal"} and slot_parts(g.resource,access.tenant.id)]

def _grant(access,resource):
    grant=next((g for g in _grants(access) if g.resource==resource),None)
    if grant is None:raise GovernanceError(404,"Managed slot unavailable.")
    return grant

def _get(conn,tenant,resource):
    return conn.execute("SELECT * FROM studio_knowledge_docs WHERE tenant=? AND resource=?",(tenant,resource)).fetchone()

def _version(conn,tenant,resource,version):
    item=conn.execute("SELECT * FROM studio_knowledge_versions WHERE tenant=? AND resource=? AND version=?",(tenant,resource,version)).fetchone()
    if item is None:raise GovernanceError(404,"Knowledge version unavailable.")
    return item

def _versions(conn,tenant,resource):
    return [dict(r) for r in conn.execute("SELECT version,chunk_count,created FROM studio_knowledge_versions WHERE tenant=? AND resource=? ORDER BY version DESC",(tenant,resource))]

def _summary(conn,tenant,grant):
    row=_get(conn,tenant,grant.resource)
    return {"resource":grant.resource,"classification":grant.classification,"model_allowed":grant.model_allowed,
            "latest_version":row["latest"] if row else 0,"published_version":row["published"] if row else None,
            "versions":_versions(conn,tenant,grant.resource)}

def slots():
    a=scope("knowledge_manage")
    with jobs.db() as conn:
        init(conn)
        return {"slots":[_summary(conn,a.tenant.id,g) for g in _grants(a)]}

def _decode(item):
    return [Chunk(**value) for value in json.loads(item["chunks"])]

def stage(request):
    a=scope("knowledge_manage")
    grant=_grant(a,request.resource)
    try:
        chunks=parse(request.resource,a.tenant.id,request.text)
    except (ConfigurationError,ValueError,UnicodeError,TypeError,OverflowError,RecursionError,csv.Error):
        raise GovernanceError(422,"Invalid document content or format.") from None
    if a.tenant.allow_model_processing:
        screen_model(request.text)
    digest=sha256(request.text.encode("utf-8")).hexdigest()
    payload=json.dumps([asdict(c) for c in chunks],ensure_ascii=False,separators=(",",":"))
    with jobs.db() as conn:
        init(conn)
        row=_get(conn,a.tenant.id,grant.resource)
        latest=row["latest"] if row else 0
        if latest and request.expected_version in {latest,latest-1} and _version(conn,a.tenant.id,grant.resource,latest)["digest"]==digest:
            return _summary(conn,a.tenant.id,grant)
        if latest!=request.expected_version:raise GovernanceError(409,"Knowledge version changed.")
        if latest>=MAX_VERSIONS:raise GovernanceError(429,"Knowledge version limit reached.")
        if row is None and (conn.execute("SELECT count(*) FROM studio_knowledge_docs").fetchone()[0]>=MAX_SLOTS or
            conn.execute("SELECT count(*) FROM studio_knowledge_docs WHERE tenant=?",(a.tenant.id,)).fetchone()[0]>=MAX_OWNER_SLOTS):
            raise GovernanceError(429,"Managed slot capacity reached.")
        used=conn.execute("SELECT coalesce(sum(length(CAST(chunks AS BLOB))),0) FROM studio_knowledge_versions").fetchone()[0]
        if used+len(payload.encode("utf-8"))>MAX_TOTAL_BYTES:raise GovernanceError(429,"Managed knowledge storage limit reached.")
        if row is None:
            conn.execute("INSERT INTO studio_knowledge_docs VALUES(?,?,1,NULL)",(a.tenant.id,grant.resource))
        else:
            conn.execute("UPDATE studio_knowledge_docs SET latest=? WHERE tenant=? AND resource=?",(latest+1,a.tenant.id,grant.resource))
        conn.execute("INSERT INTO studio_knowledge_versions VALUES(?,?,?,?,?,?,?,?,?)",
                     (a.tenant.id,grant.resource,latest+1,digest,payload,len(chunks),jobs.now(),a.principal.id,a.revision))
        return _summary(conn,a.tenant.id,grant)

def publish(request):
    a=scope("knowledge_manage")
    grant=_grant(a,request.resource)
    with jobs.db() as conn:
        init(conn)
        item=_version(conn,a.tenant.id,grant.resource,request.version)
        row=_get(conn,a.tenant.id,grant.resource)
        if row["published"]==request.version:return _summary(conn,a.tenant.id,grant)
        if row["published"]!=request.expected_published:raise GovernanceError(409,"Published version changed.")
        if a.tenant.allow_model_processing:
            screen_model(*(c.excerpt for c in _decode(item)))
        count,total=conn.execute("""SELECT count(*),coalesce(sum(v.chunk_count),0)
            FROM studio_knowledge_docs d JOIN studio_knowledge_versions v
            ON v.tenant=d.tenant AND v.resource=d.resource AND v.version=d.published
            WHERE d.tenant=? AND d.resource!=?""",(a.tenant.id,grant.resource)).fetchone()
        if count+1>MAX_PUBLISHED or total+item["chunk_count"]>MAX_PUBLISHED_CHUNKS:
            raise GovernanceError(429,"Published knowledge capacity reached.")
        conn.execute("UPDATE studio_knowledge_docs SET published=? WHERE tenant=? AND resource=?",(request.version,a.tenant.id,grant.resource))
        return _summary(conn,a.tenant.id,grant)

def withdraw(request):
    a=scope("knowledge_manage")
    grant=_grant(a,request.resource)
    with jobs.db() as conn:
        init(conn)
        row=_get(conn,a.tenant.id,grant.resource)
        if not row:raise GovernanceError(404,"Knowledge resource unavailable.")
        if row["published"] is None:return _summary(conn,a.tenant.id,grant)
        if row["published"]!=request.expected_published:raise GovernanceError(409,"Published version changed.")
        conn.execute("UPDATE studio_knowledge_docs SET published=NULL WHERE tenant=? AND resource=?",(a.tenant.id,grant.resource))
        return _summary(conn,a.tenant.id,grant)

def load_published(access):
    """Called by native chunk loader with its authenticated context. No draft retrieval."""
    if not active():return []
    if access is None or access.action not in {"knowledge","graph","generate"}:return []
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("""SELECT v.* FROM studio_knowledge_docs d JOIN studio_knowledge_versions v
            ON v.tenant=d.tenant AND v.resource=d.resource AND v.version=d.published
            WHERE d.tenant=? ORDER BY d.resource""",(access.tenant.id,))
        result=[]
        for row in rows:
            if slot_parts(row["resource"],access.tenant.id) and document_allowed(row["resource"]):
                result.extend(_decode(row))
        return result

def _corpus():
    scope("knowledge")
    try:return build_chunks(Path(os.getenv("STARTER_KNOWLEDGE_DIR","knowledge")))
    except ConfigurationError:raise GovernanceError(503,"Knowledge corpus unavailable.") from None

def catalog():
    a=scope("knowledge")
    counts=Counter(c.document for c in _corpus())
    # Group from the same snapshot rather than exposing inaccessible grant names.
    # Counts are actual available chunks, not files that failed loading.
    grants={g.resource:g for g in a.tenant.documents}
    return {"documents":[{"resource":r,"chunks":n,"classification":grants[r].classification,
            "model_allowed":grants[r].model_allowed} for r,n in sorted(counts.items())],
            "retrieval_mode":"bm25","semantic_embeddings":False,"parent_child_preview":True}

def _inspect(chunks,request):
    if request.view=="children":
        units=build_units(chunks,RetrievalOptions(parent_child=True))
        values=[{"chunk_id":u.search.chunk_id,"parent_id":u.evidence.chunk_id,"locator":u.search.locator,
                 "section":u.search.section,"profile":u.search.profile,"excerpt":u.search.excerpt} for u in units]
    else:
        values=[{"chunk_id":c.chunk_id,"parent_id":None,"locator":c.locator,"section":c.section,
                 "profile":c.profile,"excerpt":c.excerpt} for c in chunks]
    return {"resource":request.resource,"total":len(values),"offset":request.offset,
            "chunks":values[request.offset:request.offset+request.limit]}

def inspect(request):
    scope("knowledge")
    if not document_allowed(request.resource):raise GovernanceError(404,"Knowledge resource unavailable.")
    chunks=[c for c in _corpus() if c.document==request.resource]
    if not chunks:raise GovernanceError(404,"Knowledge resource unavailable.")
    try:return _inspect(chunks,request)
    except ConfigurationError:raise GovernanceError(422,"Chunk preview capacity exceeded.") from None

def inspect_version(request):
    a=scope("knowledge_manage")
    _grant(a,request.resource)
    with jobs.db() as conn:
        init(conn)
        chunks=_decode(_version(conn,a.tenant.id,request.resource,request.version))
    try:return _inspect(chunks,request)
    except ConfigurationError:raise GovernanceError(422,"Chunk preview capacity exceeded.") from None

def evaluate(request):
    scope("knowledge")
    expected=set(request.expected_documents)
    if any(not document_allowed(r) for r in expected):raise GovernanceError(404,"Expected resource unavailable.")
    if len(expected)!=len(request.expected_documents):raise GovernanceError(422,"Expected documents must be unique.")
    try:
        result=query_knowledge(KnowledgeRequest(topic=request.topic,profile=request.profile,strategy=request.strategy,limit=request.limit))
    except ConfigurationError:raise GovernanceError(503,"Knowledge retrieval unavailable.") from None
    # Document-level relevance: duplicate chunks do not inflate recall/precision.
    relevant={hit.document for hit in result.hits}&expected
    reciprocal=next((1/i for i,hit in enumerate(result.hits,1) if hit.document in expected),0.0)
    metrics=None if not expected else {"unique_relevant_documents":len(relevant),"precision_at_k":len(relevant)/request.limit,
        "recall":len(relevant)/len(expected),"reciprocal_rank":reciprocal}
    return {**result.model_dump(mode="json"),"metrics":metrics,"llm_calls":0}
