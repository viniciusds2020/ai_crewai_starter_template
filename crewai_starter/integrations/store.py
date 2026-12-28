"""Durable intent, separate human review and single-attempt external execution."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

from ..governance.policy import enabled, assert_action, read_policy, authorize, GovernanceError
from ..platform import store as jobs
from ..ops import private
from .contracts import Proposal, Decision
from .adapters import dispatch

MAX_REQUESTS = 1000
DAILY_LIMIT = 25


class IntegrationError(RuntimeError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def active():
    mode = os.getenv("STARTER_INTEGRATIONS", "off")
    if mode not in {"on", "off"}:
        raise IntegrationError(503, "Invalid integration configuration.")
    if mode == "on" and not enabled():
        raise IntegrationError(503, "Integrations require enforced governance.")
    return mode == "on"


def access(action):
    if not active():
        raise IntegrationError(503, "Integrations disabled.")
    a = assert_action(action)
    if not a:
        raise IntegrationError(403, "Authenticated integration principal required.")
    return a


def config_token(dest, policy):
    tokens = [os.getenv(d.credential_env, "") for t in policy.tenants for d in t.integrations]
    token = os.getenv(dest.credential_env, "")
    valid = re.fullmatch(r"T[A-Z0-9]{7,31}/B[A-Z0-9]{7,31}/[A-Za-z0-9]{16,128}", token) if dest.kind=="slack_webhook" else re.fullmatch(r"[A-Za-z0-9._~+/=-]{16,8192}", token)
    if (not valid or
            tokens.count(token) != 1 or token in {os.getenv(p.key_env, "") for p in policy.principals}):
        raise IntegrationError(503, "Integration credentials unavailable or not isolated.")
    return token


def validate_config():
    if not active():
        return
    policy, _ = read_policy()
    destinations = [d for t in policy.tenants for d in t.integrations]
    if not destinations:
        raise IntegrationError(503, "No integration destinations configured.")
    for d in destinations:
        config_token(d, policy)


def fingerprint(text):
    return sha256(text.encode("utf-8")).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def grant(a, alias, *, review=False):
    d = next((x for x in a.tenant.integrations if x.alias == alias), None)
    if d is None or a.principal.id not in (d.reviewers if review else d.requesters):
        raise IntegrationError(404, "Integration destination not found.")
    return d


@contextmanager
def db():
    # Existing enforced jobs may predate SaaS private-file checks.
    path = jobs.path()
    try:
        private(path.parent, directory=True)
        if path.exists() or path.is_symlink():
            private(path)
    except (ValueError, OSError):
        raise IntegrationError(503, "Integration storage must be private.") from None
    with jobs.db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS integration_requests (
            id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL,
            revision TEXT NOT NULL, event_id TEXT NOT NULL, alias TEXT NOT NULL,
            proposal TEXT NOT NULL, preview TEXT NOT NULL, credential_hash TEXT NOT NULL,
            review_digest TEXT NOT NULL, reviewer TEXT, status TEXT NOT NULL,
            created TEXT NOT NULL, updated TEXT NOT NULL, result TEXT, error TEXT,
            UNIQUE(tenant,principal,event_id))""")
        yield conn


def summary(row):
    return {"request_id": row["id"], "destination": row["alias"], "status": row["status"],
            "created_at": row["created"], "updated_at": row["updated"],
            "result": json.loads(row["result"]) if row["result"] else None,
            "error_code": row["error"]}


def catalog():
    a = access("integration_request")
    return {"destinations": [d.preview() for d in a.tenant.integrations if a.principal.id in d.requesters]}


def submit(proposal: Proposal):
    a = access("integration_request")
    if proposal.event_id.startswith("studio-"):
        raise IntegrationError(422, "Reserved integration event.")
    with db() as conn:
        return submit_in(conn,a,proposal)

def submit_in(conn,a,proposal: Proposal, *, expected_credential_hash=None):
    """Trusted composition with a studio dry-run in one transaction."""
    current=access("integration_request")
    if current!=a:raise IntegrationError(403,"Integration authorization changed.")
    d = grant(a, proposal.destination)
    if d.kind != proposal.payload.kind:
        raise IntegrationError(422, "Integration operation mismatch.")
    policy, rev = read_policy()
    if rev != a.revision:
        raise IntegrationError(409, "Integration policy changed.")
    token_hash = fingerprint(config_token(d, policy))
    if expected_credential_hash is not None and token_hash!=expected_credential_hash:
        raise IntegrationError(409, "Integration credentials changed; perform a new dry-run.")
    body = canonical(proposal.model_dump(mode="json"))
    preview = canonical(d.preview())
    existing = conn.execute("SELECT * FROM integration_requests WHERE tenant=? AND principal=? AND event_id=?",
                            (a.tenant.id, a.principal.id, proposal.event_id)).fetchone()
    if existing:
        if (existing["proposal"], existing["revision"], existing["credential_hash"]) != (body, rev, token_hash):
            raise IntegrationError(409, "Integration event already used.")
        return summary(existing)
    if conn.execute("SELECT count(*) FROM integration_requests").fetchone()[0] >= MAX_REQUESTS:
        raise IntegrationError(429, "Integration queue capacity reached.")
    day = datetime.now(timezone.utc).date().isoformat()
    if conn.execute("SELECT count(*) FROM integration_requests WHERE tenant=? AND created>=?",
                    (a.tenant.id, day)).fetchone()[0] >= DAILY_LIMIT:
        raise IntegrationError(429, "Integration daily limit reached.")
    id_ = uuid4().hex
    digest = fingerprint(canonical([id_, rev, body, preview, token_hash]))
    now = jobs.now()
    conn.execute("""INSERT INTO integration_requests
        (id,tenant,principal,revision,event_id,alias,proposal,preview,credential_hash,review_digest,status,created,updated)
        VALUES(?,?,?,?,?,?,?,?,?,?, 'pending_review',?,?)""",
                 (id_, a.tenant.id, a.principal.id, rev, proposal.event_id, d.alias,
                  body, preview, token_hash, digest, now, now))
    return summary(conn.execute("SELECT * FROM integration_requests WHERE id=?", (id_,)).fetchone())


def owned(conn, a, id_, review=False):
    row = conn.execute("SELECT * FROM integration_requests WHERE id=? AND tenant=? AND revision=?",
                       (id_, a.tenant.id, a.revision)).fetchone()
    if not row or (not review and row["principal"] != a.principal.id):
        raise IntegrationError(404, "Integration request not found.")
    grant(a, row["alias"], review=review)
    if review and row["principal"] == a.principal.id:
        raise IntegrationError(403, "Separate reviewer required.")
    return row


def status(id_):
    a = access("integration_request")
    with db() as conn:
        return summary(owned(conn, a, id_))


def list_requests():
    a = access("integration_request")
    aliases = {d.alias for d in a.tenant.integrations if a.principal.id in d.requesters}
    with db() as conn:
        rows = conn.execute("SELECT * FROM integration_requests WHERE tenant=? AND principal=? AND revision=? ORDER BY created DESC,id DESC",
                            (a.tenant.id,a.principal.id,a.revision))
        return {"requests":[summary(row) for row in rows if row["alias"] in aliases][:100]}


def pending():
    a = access("integration_review")
    aliases = {d.alias for d in a.tenant.integrations if a.principal.id in d.reviewers}
    with db() as conn:
        rows = conn.execute("SELECT * FROM integration_requests WHERE tenant=? AND revision=? AND status='pending_review' ORDER BY created,id", (a.tenant.id,a.revision))
        return {"requests":[summary(row) for row in rows if row["alias"] in aliases and row["principal"] != a.principal.id][:100]}


def preview(id_):
    a = access("integration_review")
    with db() as conn:
        r = owned(conn, a, id_, review=True)
        return {**summary(r), "proposal": json.loads(r["proposal"]), "target": json.loads(r["preview"]),
                "review_digest": r["review_digest"]}


def decide(decision: Decision):
    a = access("integration_review")
    with db() as conn:
        row = owned(conn, a, decision.request_id, review=True)
        if row["status"] != "pending_review" or row["review_digest"] != decision.review_digest:
            raise IntegrationError(409, "Integration review no longer valid.")
        policy, revision = read_policy()
        if revision != a.revision or fingerprint(config_token(grant(a, row["alias"], review=True), policy)) != row["credential_hash"]:
            raise IntegrationError(409, "Integration configuration changed.")
        state = "approved" if decision.decision == "approve" else "rejected"
        conn.execute("UPDATE integration_requests SET status=?,reviewer=?,updated=? WHERE id=?",
                     (state, a.principal.id, jobs.now(), row["id"]))
        return summary(conn.execute("SELECT * FROM integration_requests WHERE id=?", (row["id"],)).fetchone())


def claim():
    with db() as conn:
        row = conn.execute("SELECT id FROM integration_requests WHERE status='approved' ORDER BY created,id LIMIT 1").fetchone()
        if row:
            conn.execute("UPDATE integration_requests SET status='executing',updated=? WHERE id=?", (jobs.now(), row["id"]))
            return row["id"]
        return None


def finish(id_, state, result=None, error=None):
    with db() as conn:
        conn.execute("UPDATE integration_requests SET status=?,result=?,error=?,updated=? WHERE id=? AND status='executing'",
                     (state, canonical(result) if result is not None else None, error, jobs.now(), id_))


def recover():
    with db() as conn:
        conn.execute("UPDATE integration_requests SET status='unknown',error='interrupted',updated=? WHERE status='executing'",
                     (jobs.now(),))


def quarantine_restored():
    """Offline operator action before starting workers on restored state."""
    with db() as conn:
        return conn.execute("UPDATE integration_requests SET status='unknown',error='restored_state',updated=? WHERE status IN ('pending_review','approved','executing')",
                            (jobs.now(),)).rowcount


@contextmanager
def worker_authorize(row, principal_id, action):
    policy, revision = read_policy()
    p = next((p for p in policy.principals if p.id == principal_id and p.tenant == row["tenant"]), None)
    if p is None or revision != row["revision"]:
        raise IntegrationError(409, "Integration authorization changed.")
    with authorize(os.getenv(p.key_env), action) as a:
        if a is None or (a.principal.id, a.tenant.id, a.revision) != (principal_id, row["tenant"], revision):
            raise IntegrationError(409, "Integration authorization changed.")
        yield a, policy


def execute(id_):
    with db() as conn:
        row = conn.execute("SELECT * FROM integration_requests WHERE id=? AND status='executing'", (id_,)).fetchone()
    if row is None:
        return
    try:
        if not active() or row["principal"] == row["reviewer"]:
            raise IntegrationError(403, "Invalid integration authorization.")
        with worker_authorize(row, row["principal"], "integration_request") as (a, policy):
            dest = grant(a, row["alias"])
            token = config_token(dest, policy)
            proposal = Proposal.model_validate_json(row["proposal"])
            if (fingerprint(token) != row["credential_hash"] or canonical(dest.preview()) != row["preview"] or
                    fingerprint(canonical([id_, row["revision"], row["proposal"], row["preview"], row["credential_hash"]])) != row["review_digest"]):
                raise IntegrationError(409, "Integration configuration changed.")
        with worker_authorize(row, row["reviewer"], "integration_review") as (a, policy):
            if grant(a, row["alias"], review=True) != dest or read_policy()[1] != row["revision"] or config_token(dest, policy) != token:
                raise IntegrationError(409, "Integration authorization changed.")
    except Exception:
        finish(id_, "failed", error="authorization_or_configuration")
        return
    # Once dispatch starts, uncertainty must never trigger a retry.
    try:
        result = dispatch(dest, proposal, token)
        finish(id_, "completed", result=result)
    except Exception:
        finish(id_, "unknown", error="external_outcome_unconfirmed")


def run_once():
    if not active():
        return False
    id_ = claim()
    if id_ is None:
        return False
    try:
        from .flow import IntegrationFlow
        IntegrationFlow().kickoff(inputs={"request_id": id_})
    except Exception:
        finish(id_, "unknown", error="interrupted")
    return True
