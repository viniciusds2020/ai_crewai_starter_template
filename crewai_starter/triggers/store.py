"""Single-host transactional trigger store. Owner+policy scoped, bounded, opt-in."""
import os
import sqlite3
import stat
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4
from ..governance.policy import enabled, assert_action
from ..automation.contracts import AutomationResult
from ..saas import limits
from .contracts import ScheduleStatus, RunStatus

MAX_SCHEDULES = 200
MAX_RUNS = 5000


class TriggerError(RuntimeError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def now():
    return datetime.now(timezone.utc)


def path():
    enabled()
    raw = os.getenv("STARTER_TRIGGERS_DB", "").strip()
    if not raw:
        raise TriggerError(503, "Trigger storage is not configured.")
    p = Path(raw).absolute()
    if p.is_symlink() or not p.parent.is_dir() or (p.exists() and not p.is_file()):
        raise TriggerError(503, "Trigger storage unavailable.")
    return p


@contextmanager
def db():
    p = path()
    conn = None
    try:
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
        if stat.S_IMODE(p.stat().st_mode) & 0o077:
            raise TriggerError(503, "Trigger storage must be private.")
        conn = sqlite3.connect(p, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS trigger_meta (id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL)")
        mode = limits.mode()
        conn.execute("INSERT OR IGNORE INTO trigger_meta VALUES(1,?)", (mode,))
        if conn.execute("SELECT mode FROM trigger_meta WHERE id=1").fetchone()[0] != mode:
            raise TriggerError(503, "Trigger database trust mode mismatch.")
        conn.execute("""CREATE TABLE IF NOT EXISTS schedules (
            id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, revision TEXT NOT NULL,
            request TEXT NOT NULL, status TEXT NOT NULL, next_at TEXT, interval INTEGER,
            max_runs INTEGER NOT NULL, dispatched INTEGER NOT NULL DEFAULT 0)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, revision TEXT NOT NULL,
            source TEXT NOT NULL, event_id TEXT, schedule_id TEXT, request TEXT NOT NULL,
            status TEXT NOT NULL, created TEXT NOT NULL, result TEXT, error TEXT,
            UNIQUE(tenant,principal,revision,source,event_id))""")
        yield conn
        conn.commit()
    except (OSError, sqlite3.Error):
        raise TriggerError(503, "Trigger storage unavailable.") from None
    finally:
        if conn is not None:
            conn.close()


def owner():
    a = assert_action("automation")
    return (a.tenant.id, a.principal.id, a.revision) if a else ("local", "local", "local")


def _get(conn, table, id, scope):
    # table is internal constant, never caller input.
    row = conn.execute(f"SELECT * FROM {table} WHERE id=? AND tenant=? AND principal=? AND revision=?", (id, *scope)).fetchone()
    if not row:
        raise TriggerError(404, "Trigger not found.")
    return row


def _schedule(row):
    return ScheduleStatus(schedule_id=row["id"], status=row["status"], next_run_at=row["next_at"],
                          dispatched=row["dispatched"], max_runs=row["max_runs"], interval_seconds=row["interval"])


def _run(row):
    return RunStatus(run_id=row["id"], source=row["source"], schedule_id=row["schedule_id"],
                     status=row["status"], created_at=row["created"], error_code=row["error"],
                     result=AutomationResult.model_validate_json(row["result"]) if row["result"] else None)


def create_schedule(request):
    scope = owner()
    stamp = now()
    # Allow due-now and short client clock skew; bound stored schedule horizon.
    if not stamp - timedelta(minutes=5) <= request.first_run_at <= stamp + timedelta(days=365):
        raise TriggerError(422, "Schedule start outside supported window.")
    id = uuid4().hex
    with db() as conn:
        if conn.execute("SELECT count(*) FROM schedules").fetchone()[0] >= MAX_SCHEDULES:
            raise TriggerError(429, "Schedule capacity reached.")
        limits.schedule_admission(conn,scope[0])
        conn.execute("""INSERT INTO schedules(id,tenant,principal,revision,request,status,next_at,interval,max_runs)
                     VALUES(?,?,?,?,?,'active',?,?,?)""",
                     (id,*scope,request.automation.model_dump_json(),request.first_run_at.isoformat(),
                      request.interval_seconds,request.max_runs))
        return _schedule(_get(conn,"schedules",id,scope))


def schedule_status(id):
    scope = owner()
    with db() as conn:
        return _schedule(_get(conn,"schedules",id,scope))


def cancel(id):
    scope = owner()
    with db() as conn:
        row = _get(conn,"schedules",id,scope)
        if row["status"] == "active":
            conn.execute("UPDATE schedules SET status='cancelled',next_at=NULL WHERE id=?", (id,))
        return _schedule(_get(conn,"schedules",id,scope))


def list_schedules():
    scope = owner()
    with db() as conn:
        return [_schedule(row) for row in conn.execute(
            "SELECT * FROM schedules WHERE tenant=? AND principal=? AND revision=? ORDER BY id", scope)]


def _capacity(conn):
    return conn.execute("SELECT count(*) FROM runs").fetchone()[0] < MAX_RUNS


def _insert(conn, scope, source, event_id, schedule_id, payload, stamp):
    id = uuid4().hex
    conn.execute("""INSERT INTO runs(id,tenant,principal,revision,source,event_id,schedule_id,request,status,created)
                 VALUES(?,?,?,?,?,?,?,?,'queued',?)""", (id,*scope,source,event_id,schedule_id,payload,stamp))
    return id


def enqueue(source, event_id, request):
    scope = owner()
    payload = request.model_dump_json()
    with db() as conn:
        row = conn.execute("""SELECT * FROM runs WHERE tenant=? AND principal=? AND revision=? AND source=? AND event_id=?""",
                           (*scope, source, event_id)).fetchone()
        if row:
            if row["request"] != payload:
                raise TriggerError(409, "Event ID already used with a different payload.")
            return _run(row)
        if not _capacity(conn):
            raise TriggerError(429, "Trigger run capacity reached.")
        limits.trigger_admission(conn,scope[0])
        id = _insert(conn,scope,source,event_id,None,payload,now().isoformat())
        return _run(_get(conn,"runs",id,scope))


def run_status(id):
    scope = owner()
    with db() as conn:
        return _run(_get(conn,"runs",id,scope))


def list_runs():
    scope = owner()
    with db() as conn:
        return [_run(row) for row in conn.execute(
            "SELECT * FROM runs WHERE tenant=? AND principal=? AND revision=? ORDER BY created DESC,id LIMIT 100", scope)]


def dispatch_due(stamp=None):
    """Atomic schedule advance plus enqueue. Coalesce missed occurrences."""
    stamp = stamp or now()
    with db() as conn:
        if not _capacity(conn):
            return False
        if limits.on():
            plans,revision=limits.plans()
            row=None
            for candidate in conn.execute("SELECT * FROM schedules WHERE status='active' AND next_at<=? ORDER BY next_at,id",
                                          (stamp.isoformat(),)).fetchall():
                plan=plans.get(candidate["tenant"])
                if plan is None or not plan.active or candidate["revision"]!=revision:
                    conn.execute("UPDATE schedules SET status='cancelled',next_at=NULL WHERE id=?",(candidate["id"],))
                    continue
                try:
                    limits.trigger_admission(conn,candidate["tenant"],plan,stamp.date().isoformat())
                except limits.QuotaError:
                    continue
                row=candidate
                break
        else:
            row = conn.execute("SELECT * FROM schedules WHERE status='active' AND next_at<=? ORDER BY next_at,id LIMIT 1",
                               (stamp.isoformat(),)).fetchone()
        if not row:
            return False
        scope = (row["tenant"],row["principal"],row["revision"])
        _insert(conn,scope,"schedule",None,row["id"],row["request"],stamp.isoformat())
        dispatched = row["dispatched"] + 1
        next_at = None
        if dispatched < row["max_runs"]:
            next_at = (stamp + timedelta(seconds=row["interval"])).isoformat()
        conn.execute("UPDATE schedules SET dispatched=?,next_at=?,status=? WHERE id=?",
                     (dispatched,next_at,"active" if next_at else "completed",row["id"]))
        return True


def claim():
    with db() as conn:
        row = conn.execute("SELECT * FROM runs WHERE status='queued' ORDER BY created,id LIMIT 1").fetchone()
        if not row:
            return None
        conn.execute("UPDATE runs SET status='running' WHERE id=?", (row["id"],))
        return dict(row)


def finish(id, result, error):
    with db() as conn:
        row = conn.execute("SELECT schedule_id FROM runs WHERE id=? AND status='running'", (id,)).fetchone()
        if not row:
            return
        conn.execute("UPDATE runs SET status=?,result=?,error=? WHERE id=? AND status='running'",
                     ("failed" if error else "completed",result.model_dump_json() if result and not error else None,error,id))
        if error == "authorization_changed" and row["schedule_id"]:
            conn.execute("UPDATE schedules SET status='cancelled',next_at=NULL WHERE id=? AND status='active'",
                         (row["schedule_id"],))


def recover():
    with db() as conn:
        conn.execute("UPDATE runs SET status='failed',error='interrupted' WHERE status='running'")
