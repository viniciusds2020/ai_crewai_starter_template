"""Mandatory authorization decision log, separate from content and model telemetry."""
from datetime import datetime,timezone
import os
from pathlib import Path
import sqlite3
from contextlib import closing
from .policy import GovernanceError,assert_action

MAX_EVENTS=100_000
MAX_BYTES=64*1024*1024

def _db():
    try:
        value=os.getenv("STARTER_GOVERNANCE_AUDIT","").strip()
        if not value:
            raise ValueError
        path=Path(value)
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_size>MAX_BYTES)):
            raise ValueError
        # Restrictive creation; pre-existing permissions remain operator responsibility.
        fd=os.open(path,os.O_CREAT|os.O_WRONLY,0o600)
        os.close(fd)
        db=sqlite3.connect(path,timeout=5)
        db.execute("CREATE TABLE IF NOT EXISTS decisions (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, tenant TEXT, principal TEXT, action TEXT NOT NULL, decision TEXT NOT NULL, revision TEXT NOT NULL)")
        return db
    except Exception:
        raise GovernanceError(503,"Governance audit unavailable.") from None

def record(tenant,principal,action,decision,revision):
    try:
        with closing(_db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]>=MAX_EVENTS:
                raise ValueError
            db.execute("INSERT INTO decisions(timestamp,tenant,principal,action,decision,revision) VALUES (?,?,?,?,?,?)",
                       (datetime.now(timezone.utc).isoformat(),tenant,principal,action,decision,revision))
    except Exception:
        raise GovernanceError(503,"Governance audit unavailable or full.") from None

def summary():
    access=assert_action("audit")
    if access is None:
        raise GovernanceError(503,"Governance is not enabled.")
    try:
        with closing(_db()) as db:
            rows=db.execute("SELECT action,decision,COUNT(*) FROM decisions WHERE tenant=? GROUP BY action,decision ORDER BY action,decision",(access.tenant.id,)).fetchall()
            return {"tenant":access.tenant.id,"decisions":[{"action":a,"decision":d,"count":n} for a,d,n in rows]}
    except Exception:
        raise GovernanceError(503,"Governance audit unavailable.") from None
