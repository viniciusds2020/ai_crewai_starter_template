"""Operator-owned RBAC and exact resource grants; nothing from caller claims."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
from secrets import compare_digest
from typing import Literal, Annotated
import os
import re
import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, model_validator
from ..settings import ConfigurationError
from ..saas.contracts import Plan
from ..integrations.contracts import Destination

Role=Literal["reader","writer","analyst","operator","auditor","tenant_admin","integrator","integration_reviewer","knowledge_manager"]
Classification=Literal["public","internal","confidential","restricted"]
CAPABILITIES={
    "reader":{"knowledge","graph"},
    "knowledge_manager":{"knowledge","knowledge_manage"},
    "writer":{"knowledge","graph","generate","automation"},
    "analyst":{"catalog","data_query","automation"},
    "operator":{"status_global","ingest","automation"},
    "auditor":{"audit","saas_usage"},
    "tenant_admin":{"saas_usage","identity_admin","incident_manage","sandbox_review"},
    "integrator":{"integration_request"},
    "integration_reviewer":{"integration_review"},
}
ID=r"^[A-Za-z0-9_-]{1,64}$"
KEY_ENV=r"^STARTER_PRINCIPAL_[A-Z0-9_]{1,80}$"
IdentityId=Annotated[str,Field(pattern=ID)]

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True)

class Principal(Strict):
    id:str=Field(pattern=ID)
    tenant:str=Field(pattern=ID)
    key_env:str=Field(pattern=KEY_ENV)
    roles:tuple[Role,...]=Field(min_length=1,max_length=8)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.roles))!=len(self.roles):
            raise ValueError("duplicate role")
        return self

class Grant(Strict):
    resource:str=Field(min_length=1,max_length=255)
    roles:tuple[Role,...]=Field(min_length=1,max_length=8)
    principals:tuple[IdentityId,...]=Field(default=(),max_length=128)
    classification:Classification="internal"
    model_allowed:bool=Field(default=False,strict=True)

    @model_validator(mode="after")
    def validate_grant(self):
        if len(set(self.roles))!=len(self.roles) or len(set(self.principals))!=len(self.principals):
            raise ValueError("duplicate role or principal")
        if self.classification in {"confidential","restricted"} and self.model_allowed:
            raise ValueError("sensitive resources cannot be model-enabled")
        return self

class Tenant(Strict):
    id:str=Field(pattern=ID)
    allow_model_processing:bool=Field(default=False,strict=True)
    plan:Plan|None=None
    integrations:tuple[Destination,...]=Field(default=(),max_length=16)
    documents:tuple[Grant,...]=Field(default=(),max_length=128)
    tables:tuple[Grant,...]=Field(default=(),max_length=32)
    @model_validator(mode="after")
    def validate_resources(self):
        names=set()
        for grant in self.documents:
            name=grant.resource
            path=PurePosixPath(name)
            if (not name.startswith(("local/","enterprise/","multimodal/")) or path.is_absolute() or path.as_posix()!=name or any(p in {".",".."} for p in path.parts)
                or "\\" in name or any(ord(c)<32 for c in name) or any(c in name for c in "*?[]") or name in names):
                raise ValueError("invalid exact document identifier")
            if name.startswith("local/studio/") and not name.startswith(f"local/studio/{self.id}/"):
                raise ValueError("Managed knowledge cannot be granted across tenants.")
            names.add(name)
        names=set()
        for grant in self.tables:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}",grant.resource) or grant.resource.casefold() in names:
                raise ValueError("invalid table identifier")
            names.add(grant.resource.casefold())
        return self

class Policy(Strict):
    version:Literal[1]=1
    tenants:tuple[Tenant,...]=Field(min_length=1,max_length=32)
    principals:tuple[Principal,...]=Field(min_length=1,max_length=128)
    @model_validator(mode="after")
    def validate_identities(self):
        tenants={t.id for t in self.tenants}
        if len(tenants)!=len(self.tenants) or any(p.tenant not in tenants for p in self.principals):
            raise ValueError("unknown or duplicate tenant")
        if len({(p.tenant,p.id) for p in self.principals})!=len(self.principals) or len({p.key_env for p in self.principals})!=len(self.principals):
            raise ValueError("duplicate identity or key reference")
        destinations = [d for t in self.tenants for d in t.integrations]
        if len({d.credential_env for d in destinations}) != len(destinations):
            raise ValueError("Integration credentials must have distinct references.")
        classifications={}
        for tenant in self.tenants:
            identities={p.id for p in self.principals if p.tenant==tenant.id}
            roles = {p.id:set(p.roles) for p in self.principals if p.tenant==tenant.id}
            if len({d.alias for d in tenant.integrations}) != len(tenant.integrations):
                raise ValueError("Duplicate integration alias.")
            for d in tenant.integrations:
                if any("integrator" not in roles.get(p,set()) for p in d.requesters) or any("integration_reviewer" not in roles.get(p,set()) for p in d.reviewers):
                    raise ValueError("Invalid integration principal grant.")
            for kind,grants in (("document",tenant.documents),("table",tenant.tables)):
                for grant in grants:
                    if not set(grant.principals)<=identities:
                        raise ValueError("unknown principal in grant")
                    key=(kind,grant.resource.casefold() if kind=="table" else grant.resource)
                    if key in classifications and classifications[key]!=grant.classification:
                        raise ValueError("inconsistent classification for shared resource")
                    classifications[key]=grant.classification
        return self

class GovernanceError(ConfigurationError):
    def __init__(self,status:int,message:str):
        self.status=status
        super().__init__(message)

@dataclass(frozen=True)
class Access:
    principal:Principal
    tenant:Tenant
    revision:str
    action:str
    capabilities:frozenset[str]

_context:ContextVar[Access|None]=ContextVar("starter_access",default=None)

def saas_enabled():
    mode=os.getenv("STARTER_SAAS_MODE","off").strip()
    if mode not in {"off","on"}:
        raise GovernanceError(503,"Invalid SaaS mode.")
    return mode=="on"


def enabled():
    load_dotenv(Path.cwd()/".env",override=False)
    mode=os.getenv("STARTER_GOVERNANCE_MODE","local").strip()
    if mode not in {"local","enforced"}:
        raise GovernanceError(503,"Invalid governance mode.")
    production=os.getenv("STARTER_PRODUCTION_MODE","off").strip()
    if production not in {"off","on"} or (production=="on" and not saas_enabled()):
        raise GovernanceError(503,"Invalid production governance configuration.")
    if saas_enabled() and mode!="enforced":
        raise GovernanceError(503,"SaaS mode requires enforced governance.")
    return mode=="enforced"

def read_policy():
    path=Path(os.getenv("STARTER_GOVERNANCE_POLICY","governance/policy.yaml"))
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            raw=stream.read(128*1024+1)
        if len(raw)>128*1024:
            raise ValueError
        policy=Policy.model_validate(yaml.safe_load(raw))
        if saas_enabled() and any(t.plan is None for t in policy.tenants):
            raise ValueError("Missing tenant plan.")
        return policy,sha256(raw).hexdigest()
    except Exception:
        raise GovernanceError(503,"Governance policy unavailable or invalid.") from None

def current():
    access=_context.get()
    if access is not None:
        return access
    if enabled():
        raise GovernanceError(403,"Governed operation requires an authenticated principal.")
    return None

def assert_action(*actions):
    access=current()
    if access and access.action not in actions:
        raise GovernanceError(403,"Operation not permitted.")
    return access

def can_model(access=None):
    access=access if access is not None else current()
    return access is None or access.tenant.allow_model_processing

def _record(access,action,decision,revision):
    from .audit import record
    record(access.principal.tenant if access else None,access.principal.id if access else None,
           action,decision,revision)

@contextmanager
def authorize(provided,action):
    """Authenticate on every request, with one immutable policy snapshot per call."""
    if not enabled():
        yield None
        return
    policy,revision=read_policy()
    candidates=[]
    for principal in policy.principals:
        key=os.getenv(principal.key_env,"")
        if not 32<=len(key)<=512 or not key.strip() or key!=key.strip():
            raise GovernanceError(503,"Principal credential configuration invalid.")
        candidates.append((principal,sha256(key.encode()).digest()))
    if len({digest for _,digest in candidates})!=len(candidates):
        raise GovernanceError(503,"Principal credentials must be unique.")
    digest=sha256(provided.encode()).digest() if isinstance(provided,str) and len(provided)<=512 else b""
    matched=None
    for principal,expected in candidates:
        if compare_digest(digest,expected):
            matched=principal
    if matched is None:
        _record(None,action,"denied",revision)
        raise GovernanceError(401,"Invalid or missing principal credential.")
    tenant=next(t for t in policy.tenants if t.id==matched.tenant)
    capabilities=frozenset({"identity"}|set().union(*(CAPABILITIES[r] for r in matched.roles)))
    if saas_enabled():
        capabilities=capabilities-{"status_global","ingest"}
    access=Access(matched,tenant,revision,action,capabilities)
    if (action not in capabilities or (action=="generate" and not tenant.allow_model_processing)
            or (saas_enabled() and (tenant.plan is None or not tenant.plan.active or action in {"status_global","ingest"}))):
        _record(access,action,"denied",revision)
        raise GovernanceError(403,"Operation not permitted.")
    # Authorization audit is mandatory and happens before any data/model call.
    _record(access,action,"allowed",revision)
    token=_context.set(access)
    try:
        yield access
    finally:
        _context.reset(token)

@contextmanager
def within_action(action):
    """Trusted composition of authorized actions; keep the authenticated identity and revision."""
    access=current()
    if access is None:
        yield None
        return
    if (action not in access.capabilities or
        (action=="generate" and not access.tenant.allow_model_processing)):
        _record(access,action,"denied",access.revision)
        raise GovernanceError(403,"Operation not permitted.")
    scoped=Access(access.principal,access.tenant,access.revision,action,access.capabilities)
    _record(scoped,action,"allowed",access.revision)
    token=_context.set(scoped)
    try:
        yield scoped
    finally:
        _context.reset(token)


def cli_authorize(action):
    enabled()  # resolve .env before reading credentials
    return authorize(os.getenv("STARTER_GOVERNANCE_CLI_KEY"),action)

def document_allowed(name):
    access=assert_action("knowledge","graph","generate")
    if access is None:
        return True
    return any(g.resource==name and set(g.roles).intersection(access.principal.roles)
               and (not g.principals or access.principal.id in g.principals)
               and (access.action!="generate" or g.model_allowed) for g in access.tenant.documents)

def table_allowed(name,*,model=False):
    access=assert_action("catalog","data_query")
    if access is None:
        return True
    return any(g.resource.casefold()==name.casefold() and set(g.roles).intersection(access.principal.roles)
               and (not g.principals or access.principal.id in g.principals)
               and (not model or g.model_allowed) for g in access.tenant.tables)

# A small fail-closed screening layer, not general PII detection or DLP.
_SENSITIVE=(
    re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:password|senha|api[_ -]?key|access[_ -]?token|secret)\s*[:=]\s*[\"']?[^\s\"',;]{8,}"),
    re.compile(r"\b(?:ghp_|github_pat_|sk-|gsk_)[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"),
)

def screen_persisted_text(*values):
    """Apply the existing secret/CPF heuristic to persisted design text, even without model access."""
    access=assert_action("automation","integration_request")
    if access and any(pattern.search(value) for value in values for pattern in _SENSITIVE):
        _record(access,access.action,"denied",access.revision)
        raise GovernanceError(403,"Sensitive design text blocked.")

def screen_model(*values):
    access=current()
    if access is None:
        return
    if not access.tenant.allow_model_processing:
        _record(access,access.action,"model_blocked",access.revision)
        raise GovernanceError(403,"Model processing not permitted.")
    if any(pattern.search(value) for value in values for pattern in _SENSITIVE):
        _record(access,access.action,"model_blocked",access.revision)
        raise GovernanceError(403,"Model processing blocked by sensitive-data screening.")

def identity():
    access=assert_action("identity")
    if access is None:
        return {"mode":"local","tenant":None,"principal":None,"roles":[],"capabilities":[]}
    return {"mode":"enforced","tenant":access.tenant.id,"principal":access.principal.id,
            "roles":list(access.principal.roles),"capabilities":sorted(access.capabilities)}
