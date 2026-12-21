"""OIDC code + PKCE, exact subject mapping to existing governed principals.
No access or refresh tokens from the provider are retained.
"""
from contextlib import contextmanager, closing
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe, compare_digest
from urllib.parse import urlsplit, urlencode, quote_plus
import base64
import json
import os
import sqlite3
import time

import httpx
import jwt
from pydantic import BaseModel, ConfigDict, Field, model_validator
from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from ..governance.policy import enabled, saas_enabled, read_policy, authorize, assert_action, GovernanceError, ID
from ..governance.audit import record
from ..portal import available, HEADERS

SESSION = "__Host-dataflow-session"
STATE = "__Host-dataflow-oidc"
MAX_PENDING = 512
MAX_SESSIONS = 2048
STATE_TTL = 300


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Binding(Strict):
    subject: str = Field(min_length=1, max_length=255)
    tenant: str = Field(pattern=ID)
    principal: str = Field(pattern=ID)


class Key(Strict):
    kty: str = Field(pattern="^RSA$")
    kid: str = Field(min_length=1, max_length=128)
    n: str = Field(min_length=64, max_length=1500, pattern=r"^[A-Za-z0-9_-]+$")
    e: str = Field(min_length=1, max_length=12, pattern=r"^[A-Za-z0-9_-]+$")

    def public_key(self):
        key=jwt.algorithms.RSAAlgorithm.from_jwk(self.model_dump_json())
        if not 2048 <= key.key_size <= 8192:
            raise ValueError("Invalid RSA key size.")
        return key


class Config(Strict):
    issuer: str = Field(min_length=10, max_length=512)
    authorization_endpoint: str = Field(min_length=10, max_length=512)
    token_endpoint: str = Field(min_length=10, max_length=512)
    origin: str = Field(min_length=10, max_length=255)
    client_id: str = Field(min_length=1, max_length=255)
    session_seconds: int = Field(default=1800, strict=True, ge=120, le=3600)
    keys: tuple[Key,...] = Field(min_length=1, max_length=8)
    bindings: tuple[Binding,...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def verify(self):
        for url in (self.issuer,self.authorization_endpoint,self.token_endpoint,self.origin):
            p=urlsplit(url)
            if p.scheme!="https" or not p.hostname or p.username or p.password or p.fragment or p.query or "\\" in url or any(ord(c)<=32 for c in url):
                raise ValueError("HTTPS URLs required.")
        u=urlsplit(self.origin)
        if u.path or self.origin != f"https://{u.netloc}":
            raise ValueError("Canonical HTTPS origin required.")
        if len({k.kid for k in self.keys})!=len(self.keys) or len({b.subject for b in self.bindings})!=len(self.bindings) or len({(b.tenant,b.principal) for b in self.bindings})!=len(self.bindings):
            raise ValueError("Duplicate identity or key.")
        for k in self.keys:
            k.public_key()
        return self

    @property
    def redirect_uri(self):
        return self.origin+"/v1/identity/callback"


def active():
    mode=os.getenv("STARTER_IDENTITY","off")
    if mode not in {"on","off"}:
        raise GovernanceError(503,"Invalid identity mode.")
    return mode=="on"


def load():
    if not active():
        raise GovernanceError(404,"SSO unavailable.")
    try:
        available()
        if not enabled() or not saas_enabled():
            raise ValueError
        path=Path(os.environ["STARTER_IDENTITY_CONFIG"])
        if path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as f:
            raw=f.read(128*1024+1)
        if len(raw)>128*1024:
            raise ValueError
        config=Config.model_validate_json(raw)
        policy,rev=read_policy()
        known={(p.tenant,p.id) for p in policy.principals}
        if any((b.tenant,b.principal) not in known for b in config.bindings):
            raise ValueError
        secret=os.environ["STARTER_OIDC_CLIENT_SECRET"]
        if not 1<=len(secret)<=4096 or any(ord(c)<32 for c in secret):
            raise ValueError
        return config,policy,rev,sha256(raw).hexdigest()
    except Exception:
        raise GovernanceError(503,"SSO configuration unavailable or invalid.") from None


def digest(s):
    return sha256(s.encode()).hexdigest()


def random_token():
    return token_urlsafe(32)


def valid_token(s):
    return isinstance(s,str) and len(s)==43 and all(c.isascii() and (c.isalnum() or c in "_-") for c in s)


@contextmanager
def db():
    """Ephemeral auth state is private and deliberately excluded from app backups."""
    from ..ops import private, DB_ENV
    try:
        path=Path(os.environ["STARTER_IDENTITY_DB"]).absolute()
        private(path.parent,directory=True)
        if any(path.resolve()==Path(os.environ[e]).absolute().resolve() for e in DB_ENV.values() if os.getenv(e)):
            raise ValueError
        if path.is_symlink():
            raise ValueError
        try:
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
        except FileExistsError:
            pass
        private(path)
        if path.stat().st_nlink!=1 or path.stat().st_size>16*1024*1024:
            raise ValueError
        with closing(sqlite3.connect(path,timeout=5,isolation_level=None)) as conn:
            conn.row_factory=sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""CREATE TABLE IF NOT EXISTS login_attempts (
                state TEXT PRIMARY KEY, nonce TEXT NOT NULL, verifier TEXT NOT NULL,
                expires INTEGER NOT NULL, config_rev TEXT NOT NULL, policy_rev TEXT NOT NULL)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS browser_sessions (
                token TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL,
                expires INTEGER NOT NULL, config_rev TEXT NOT NULL, policy_rev TEXT NOT NULL)""")
            yield conn
            conn.commit()
    except (OSError,KeyError,sqlite3.Error,ValueError):
        raise GovernanceError(503,"Identity state unavailable.") from None


def preflight():
    load()
    with db():
        pass


def same_origin(request: Request, config, *, mutation=False):
    if request.headers.get("X-Portal-Session")!="1":
        raise GovernanceError(403,"Portal session header required.")
    origin=request.headers.get("Origin")
    if (origin is not None and origin!=config.origin) or (mutation and origin!=config.origin):
        raise GovernanceError(403,"Cross-origin operation denied.")
    if request.headers.get("Sec-Fetch-Site") not in (None,"same-origin"):
        raise GovernanceError(403,"Cross-origin operation denied.")


def set_cookie(response,name,value,age):
    response.set_cookie(name,value,max_age=age,secure=True,httponly=True,samesite="lax",path="/")


def delete_cookie(response,name):
    response.delete_cookie(name,secure=True,httponly=True,samesite="lax",path="/")


def begin(request):
    config,_,rev,crev=load()
    same_origin(request,config,mutation=True)
    state,nonce,verifier=random_token(),random_token(),random_token()
    now=int(time.time())
    # Bind state to the browser (HttpOnly cookie), and consume before token exchange.
    with db() as conn:
        conn.execute("DELETE FROM login_attempts WHERE expires<=?",(now,))
        previous=request.cookies.get(STATE)
        if valid_token(previous):
            conn.execute("DELETE FROM login_attempts WHERE state=?",(digest(previous),))
        if conn.execute("SELECT count(*) FROM login_attempts").fetchone()[0]>=MAX_PENDING:
            raise GovernanceError(429,"Too many login attempts.")
        conn.execute("INSERT INTO login_attempts VALUES(?,?,?,?,?,?)",(digest(state),nonce,verifier,now+STATE_TTL,crev,rev))
    challenge=base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params={"response_type":"code","client_id":config.client_id,"redirect_uri":config.redirect_uri,
            "scope":"openid","state":state,"nonce":nonce,"code_challenge":challenge,"code_challenge_method":"S256"}
    response=JSONResponse({"authorization_url":config.authorization_endpoint+"?"+urlencode(params)},headers=HEADERS)
    set_cookie(response,STATE,state,STATE_TTL)
    return response


def exchange(config,code,verifier):
    # Operator-owned endpoint only; no discovery/redirects, no caller-selected URLs.
    try:
        with httpx.Client(timeout=10,follow_redirects=False,trust_env=False) as client:
            with client.stream("POST",config.token_endpoint,
                data={"grant_type":"authorization_code","code":code,"redirect_uri":config.redirect_uri,"code_verifier":verifier},
                auth=(quote_plus(config.client_id),quote_plus(os.environ["STARTER_OIDC_CLIENT_SECRET"])),
                headers={"Accept":"application/json"}) as response:
                response.raise_for_status()
                raw=bytearray()
                for part in response.iter_bytes():
                    raw.extend(part)
                    if len(raw)>65536:
                        raise ValueError
        token=json.loads(raw)["id_token"]
        if not isinstance(token,str) or len(token)>16384:
            raise ValueError
        return token
    except Exception:
        raise GovernanceError(401,"SSO token exchange failed.") from None


def claims(config,token,nonce):
    try:
        header=jwt.get_unverified_header(token)
        if header.get("alg")!="RS256" or header.get("crit"):
            raise ValueError
        key=next(k for k in config.keys if k.kid==header.get("kid"))
        c=jwt.decode(token,key.public_key(),algorithms=["RS256"],issuer=config.issuer,
                     audience=config.client_id,options={"require":["iss","aud","sub","exp","iat","nonce"]},leeway=0)
        if not isinstance(c["sub"],str) or not isinstance(c["nonce"],str) or not compare_digest(c["nonce"],nonce):
            raise ValueError
        aud=c["aud"]
        if (isinstance(aud,list) and len(aud)>1 and c.get("azp")!=config.client_id) or ("azp" in c and c["azp"]!=config.client_id):
            raise ValueError
        if type(c["iat"]) is not int or type(c["exp"]) is not int or c["iat"]<int(time.time())-STATE_TTL:
            raise ValueError
        return c
    except Exception:
        raise GovernanceError(401,"SSO identity token invalid.") from None


def callback(request):
    config,policy,rev,crev=load()
    state=request.query_params.get("state")
    cookie=request.cookies.get(STATE)
    code=request.query_params.get("code")
    if not valid_token(state) or not valid_token(cookie) or not compare_digest(state,cookie):
        raise GovernanceError(401,"SSO state invalid.")
    with db() as conn:
        row=conn.execute("SELECT * FROM login_attempts WHERE state=?",(digest(state),)).fetchone()
        conn.execute("DELETE FROM login_attempts WHERE state=?",(digest(state),))
    if not row or row["expires"]<=int(time.time()) or row["config_rev"]!=crev or row["policy_rev"]!=rev or not code or len(code)>2048 or request.query_params.get("error"):
        raise GovernanceError(401,"SSO attempt invalid or expired.")
    c=claims(config,exchange(config,code,row["verifier"]),row["nonce"])
    binding=next((b for b in config.bindings if b.subject==c["sub"]),None)
    if binding is None:
        record(None,None,"sso_login","denied",rev)
        raise GovernanceError(403,"Identity has not been onboarded.")
    principal=next(p for p in policy.principals if (p.tenant,p.id)==(binding.tenant,binding.principal))
    with authorize(os.getenv(principal.key_env),"identity") as access:
        if (access.principal.tenant,access.principal.id,access.revision)!=(binding.tenant,binding.principal,rev):
            raise GovernanceError(403,"SSO identity changed.")
    # Recheck configuration after the network call, before creating session.
    _,_,latest,latest_config=load()
    if latest!=rev or latest_config!=crev:
        raise GovernanceError(409,"Identity configuration changed.")
    token=random_token()
    now=int(time.time())
    expires=min(now+config.session_seconds,c["exp"])
    if expires<=now:
        raise GovernanceError(401,"SSO token expired.")
    with db() as conn:
        conn.execute("DELETE FROM browser_sessions WHERE expires<=?",(now,))
        previous=request.cookies.get(SESSION)
        if valid_token(previous):
            conn.execute("DELETE FROM browser_sessions WHERE token=?",(digest(previous),))
        if conn.execute("SELECT count(*) FROM browser_sessions").fetchone()[0]>=MAX_SESSIONS:
            raise GovernanceError(429,"Session capacity reached.")
        record(binding.tenant,binding.principal,"sso_login","allowed",rev)
        conn.execute("INSERT INTO browser_sessions VALUES(?,?,?,?,?,?)",(digest(token),binding.tenant,binding.principal,expires,crev,rev))
    response=RedirectResponse("/portal",status_code=303,headers=HEADERS)
    delete_cookie(response,STATE)
    set_cookie(response,SESSION,token,expires-now)
    return response


@contextmanager
def browser_authorize(request,action):
    config,policy,rev,crev=load()
    same_origin(request,config,mutation=request.method not in {"GET","HEAD"})
    token=request.cookies.get(SESSION)
    if not valid_token(token):
        raise GovernanceError(401,"Session missing or revoked.")
    with db() as conn:
        row=conn.execute("SELECT * FROM browser_sessions WHERE token=?",(digest(token),)).fetchone()
    if not row or row["expires"]<=int(time.time()) or row["config_rev"]!=crev or row["policy_rev"]!=rev:
        raise GovernanceError(401,"Session expired or revoked.")
    principal=next((p for p in policy.principals if (p.tenant,p.id)==(row["tenant"],row["principal"])),None)
    if principal is None or not any((b.tenant,b.principal)==(principal.tenant,principal.id) for b in config.bindings):
        raise GovernanceError(401,"Session identity unavailable.")
    with authorize(os.getenv(principal.key_env),action) as access:
        if (access.principal.tenant,access.principal.id,access.revision)!=(row["tenant"],row["principal"],rev):
            raise GovernanceError(401,"Session identity changed.")
        yield access


def logout(request):
    config,_,rev,_=load()
    same_origin(request,config,mutation=True)
    token=request.cookies.get(SESSION)
    if valid_token(token):
        with db() as conn:
            row=conn.execute("SELECT * FROM browser_sessions WHERE token=?",(digest(token),)).fetchone()
            if row:
                record(row["tenant"],row["principal"],"sso_logout","allowed",rev)
                conn.execute("DELETE FROM browser_sessions WHERE token=?",(digest(token),))
    response=JSONResponse({"status":"signed_out"},headers=HEADERS)
    delete_cookie(response,SESSION)
    delete_cookie(response,STATE)
    return response


def members():
    access=assert_action("identity_admin")
    config,policy,rev,crev=load()
    if not access or access.revision!=rev:
        raise GovernanceError(403,"Identity management denied.")
    now=int(time.time())
    with db() as conn:
        counts={r["principal"]:r["n"] for r in conn.execute("SELECT principal,count(*) n FROM browser_sessions WHERE tenant=? AND expires>? AND config_rev=? AND policy_rev=? GROUP BY principal",(access.tenant.id,now,crev,rev))}
    return {"tenant":access.tenant.id,"members":[{"principal":p.id,"roles":list(p.roles),
        "sso_enrolled":any((b.tenant,b.principal)==(p.tenant,p.id) for b in config.bindings),
        "active_sessions":counts.get(p.id,0)} for p in policy.principals if p.tenant==access.tenant.id]}


class Revoke(Strict):
    principal: str=Field(pattern=ID)


def revoke(request):
    access=assert_action("identity_admin")
    _,policy,rev,_=load()
    if not access or access.revision!=rev:
        raise GovernanceError(403,"Identity management denied.")
    if not any((p.tenant,p.id)==(access.tenant.id,request.principal) for p in policy.principals):
        raise GovernanceError(404,"Member not found.")
    with db() as conn:
        record(access.tenant.id,access.principal.id,"sso_revoke","allowed",rev)
        result=conn.execute("DELETE FROM browser_sessions WHERE tenant=? AND principal=?",(access.tenant.id,request.principal))
        return {"revoked":result.rowcount}


def purge():
    """Offline operator action; no old sessions are restored with application data."""
    load()
    with db() as conn:
        conn.execute("DELETE FROM browser_sessions")
        conn.execute("DELETE FROM login_attempts")


def onboard(*, tenant, principal, subject):
    """Offline operator adds exactly one mapping; never edits policy or creates roles."""
    from tempfile import NamedTemporaryFile
    from ..ops import private
    config,policy,_,crev=load()
    binding=Binding(tenant=tenant,principal=principal,subject=subject)
    target=next((p for p in policy.principals if (p.tenant,p.id)==(tenant,principal)),None)
    company=next((t for t in policy.tenants if t.id==tenant),None)
    if target is None or company is None or company.plan is None or not company.plan.active:
        raise GovernanceError(403,"Principal or active tenant unavailable.")
    # Revalidate, including both sides of one-to-one binding.
    try:
        proposed=Config.model_validate({**config.model_dump(),"bindings":[*config.bindings,binding]})
        path=Path(os.environ["STARTER_IDENTITY_CONFIG"]).absolute()
        private(path)
        if path.stat().st_nlink!=1 or sha256(path.read_bytes()).hexdigest()!=crev:
            raise ValueError
        content=(proposed.model_dump_json(indent=2)+"\n").encode()
        if len(content)>128*1024:
            raise ValueError
        with NamedTemporaryFile(dir=path.parent,prefix=".identity-",delete=False) as f:
            tmp=Path(f.name)
            try:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
                if sha256(path.read_bytes()).hexdigest()!=crev:
                    raise ValueError
                os.replace(tmp,path)
            finally:
                tmp.unlink(missing_ok=True)
    except Exception:
        raise GovernanceError(409,"Identity onboarding failed; configuration unchanged if validation failed.") from None
