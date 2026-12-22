"""Durable incident evaluation and notification outbox (single host)."""
import hashlib
import os
from pathlib import Path
from uuid import uuid4
from filelock import FileLock
from ..governance.policy import GovernanceError, assert_action
from ..operations import service as operations
from ..platform import store as jobs
from .contracts import Profile
from . import adapters

GLOBAL="@deployment"
SLOT=operations.SLOT_SECONDS
SIGNALS={
    "api_success_bps":("high","Inspect 5xx rates, service logs and dependency health."),
    "api_p95_ms":("medium","Inspect latency, queues and provider response times."),
    "job_success_bps":("high","Inspect failed agent jobs and provider configuration; do not replay blindly."),
    "job_queue_p95_ms":("medium","Inspect worker heartbeat, capacity and queue backlog."),
    "readiness":("critical","Inspect preflight, worker heartbeats and storage; confirm external reachability."),
}
MAX_INCIDENTS=4000
MAX_OUTBOX=12000
MAX_MONITORS=1024


def active():
    flag=os.getenv("STARTER_INCIDENTS","off")
    if flag not in ("off","on") or (flag=="on" and not operations.active()):
        raise GovernanceError(503,"Invalid incident configuration.")
    return flag=="on"


def profile():
    if not active():
        raise GovernanceError(404,"Incident management is disabled.")
    try:
        path=Path(os.environ["STARTER_INCIDENT_PROFILE"])
        if path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as f:
            raw=f.read(65537)
        if len(raw)>65536:
            raise ValueError
        config=Profile.model_validate_json(raw)
        _,plans=operations.profile()
        for route in config.routes:
            if route.scope!=GLOBAL and (route.scope not in plans or not plans[route.scope].active):
                raise ValueError
            adapters.credential(route)
        return config,plans
    except Exception:
        raise GovernanceError(503,"Incident profile unavailable or invalid.") from None


def preflight():
    profile()


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS incident_monitor (
        scope TEXT NOT NULL, signal TEXT NOT NULL, slot INTEGER NOT NULL,
        outcome TEXT NOT NULL, streak INTEGER NOT NULL, PRIMARY KEY(scope,signal))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS incidents (
        id TEXT PRIMARY KEY, scope TEXT NOT NULL, signal TEXT NOT NULL,
        severity TEXT NOT NULL, state TEXT NOT NULL, opened_slot INTEGER NOT NULL,
        acknowledged_at TEXT, acknowledged_by TEXT, resolved_slot INTEGER)""")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS incident_active
        ON incidents(scope,signal) WHERE state IN ('open','acknowledged')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS incident_outbox (
        id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, scope TEXT NOT NULL,
        event TEXT NOT NULL, route TEXT NOT NULL, fingerprint TEXT NOT NULL,
        state TEXT NOT NULL, created_slot INTEGER NOT NULL, updated_at TEXT,
        UNIQUE(incident_id,event,route))""")


def _fingerprint(route):
    # Include destination binding without storing the webhook URL or password.
    binding=adapters.credential(route) if route.channel!="email" else ""
    return hashlib.sha256((route.model_dump_json()+"\n"+binding).encode()).hexdigest()


def _queue(conn, config, incident_id, scope, event, slot):
    for route in config.routes:
        if route.scope!=scope:
            continue
        if conn.execute("SELECT count(*) FROM incident_outbox").fetchone()[0]>=MAX_OUTBOX:
            raise GovernanceError(503,"Incident notification capacity reached.")
        conn.execute("INSERT INTO incident_outbox VALUES(?,?,?,?,?,?, 'pending',?,NULL)",
                     (uuid4().hex,incident_id,scope,event,route.alias,_fingerprint(route),slot))


def _apply(conn,config,scope,signal,slot,outcome):
    prev=conn.execute("SELECT slot,outcome,streak FROM incident_monitor WHERE scope=? AND signal=?",(scope,signal)).fetchone()
    if prev and slot<=prev["slot"]:
        return None
    if prev is None and conn.execute("SELECT count(*) FROM incident_monitor").fetchone()[0]>=MAX_MONITORS:
        raise GovernanceError(503,"Incident monitoring capacity reached.")
    streak=prev["streak"]+1 if prev and prev["slot"]==slot-1 and prev["outcome"]==outcome and outcome!="no_data" else (0 if outcome=="no_data" else 1)
    conn.execute("INSERT OR REPLACE INTO incident_monitor VALUES(?,?,?,?,?)",(scope,signal,slot,outcome,streak))
    row=conn.execute("SELECT id FROM incidents WHERE scope=? AND signal=? AND state IN ('open','acknowledged')",(scope,signal)).fetchone()
    if outcome=="fail" and streak>=config.failure_slots and row is None:
        if conn.execute("SELECT count(*) FROM incidents").fetchone()[0]>=MAX_INCIDENTS:
            raise GovernanceError(503,"Incident capacity reached.")
        id_=uuid4().hex
        conn.execute("INSERT INTO incidents VALUES(?,?,?,?, 'open',?,NULL,NULL,NULL)",(id_,scope,signal,SIGNALS[signal][0],slot))
        _queue(conn,config,id_,scope,"opened",slot)
        return "opened"
    if outcome=="pass" and streak>=config.recovery_slots and row:
        conn.execute("UPDATE incidents SET state='resolved',resolved_slot=? WHERE id=?",(slot,row["id"]))
        _queue(conn,config,row["id"],scope,"resolved",slot)
        return "resolved"
    return None


def scan():
    config,plans=profile()
    slot=int(operations.clock().timestamp())//SLOT
    observations=[]
    report_errors=0
    for tenant,plan in sorted(plans.items()):
        if not plan.active:
            continue
        try:
            report=operations.operator_report(tenant,config.report_days)
            outcomes={signal:report["objectives"][signal]["status"] for signal in SIGNALS if signal!="readiness"}
            if any(value not in ("pass","fail","no_data") for value in outcomes.values()):
                raise ValueError("Invalid SLO outcome.")
        except Exception:
            # A broken tenant report must not suppress deployment readiness detection.
            report_errors+=1
            outcomes={signal:"no_data" for signal in SIGNALS if signal!="readiness"}
        observations.extend((tenant,signal,outcome) for signal,outcome in outcomes.items())
    if int(operations.clock().timestamp())//SLOT!=slot:
        raise GovernanceError(503,"Incident evaluation exceeded its UTC slot.")
    with jobs.db() as conn:
        init(conn)
        operations.init(conn)
        sample=conn.execute("SELECT ready FROM operational_readiness WHERE slot=?",(slot,)).fetchone()
        observations.append((GLOBAL,"readiness","no_data" if sample is None else ("pass" if sample[0] else "fail")))
        result={"slot":slot,"evaluated":len(observations),"report_errors":report_errors,"opened":0,"resolved":0}
        for scope,signal,outcome in observations:
            transition=_apply(conn,config,scope,signal,slot,outcome)
            if transition:
                result[transition]+=1
    return result


def _view(row):
    return {"incident_id":row["id"],"signal":row["signal"],"severity":row["severity"],"state":row["state"],
            "opened_slot":row["opened_slot"],"acknowledged_at":row["acknowledged_at"],
            "resolved_slot":row["resolved_slot"],"runbook":SIGNALS[row["signal"]][1]}


def _list(scope):
    with jobs.db() as conn:
        init(conn)
        rows=conn.execute("SELECT * FROM incidents WHERE scope=? ORDER BY (state='resolved'), opened_slot DESC,id LIMIT 100",(scope,)).fetchall()
        return {"incidents":[_view(row) for row in rows]}


def list_current():
    access=assert_action("saas_usage")
    profile()
    return _list(access.tenant.id)


def operator_list(scope):
    _,plans=profile()
    if scope!=GLOBAL and scope not in plans:
        raise GovernanceError(404,"Incident scope unavailable.")
    return _list(scope)


def _ack(scope,id_,actor):
    with jobs.db() as conn:
        init(conn)
        row=conn.execute("SELECT * FROM incidents WHERE id=? AND scope=?",(id_,scope)).fetchone()
        if row is None:
            raise GovernanceError(404,"Incident not found.")
        if row["state"]=="resolved":
            raise GovernanceError(409,"Incident already resolved.")
        if row["state"]=="open":
            conn.execute("UPDATE incidents SET state='acknowledged',acknowledged_at=?,acknowledged_by=? WHERE id=?",
                         (operations.clock().isoformat(),actor,id_))
        return _view(conn.execute("SELECT * FROM incidents WHERE id=?",(id_,)).fetchone())


def acknowledge(id_):
    access=assert_action("incident_manage")
    profile()
    return _ack(access.tenant.id,id_,access.principal.id)


def operator_ack(scope,id_):
    _,plans=profile()
    if scope!=GLOBAL and scope not in plans:
        raise GovernanceError(404,"Incident scope unavailable.")
    return _ack(scope,id_,"operator")


def _message(row):
    # Fixed codes and ID only; no client content or raw exceptions.
    return ("Data-Flow incident "+row["event"]+"\nScope: "+row["scope"]+
            "\nIncident: "+row["incident_id"]+"\nSignal: "+row["signal"]+
            "\nSeverity: "+row["severity"]+"\nRunbook: "+SIGNALS[row["signal"]][1])


def deliver(limit=20):
    if type(limit) is not int or not 1<=limit<=20:
        raise ValueError("Invalid delivery limit.")
    config,_=profile()
    routes={r.alias:r for r in config.routes}
    result={"delivered":0,"uncertain":0,"blocked":0}
    # Serialize delivery across processes; a crashed sender is never auto-replayed.
    with FileLock(str(jobs.path())+".incident-delivery.lock",timeout=0):
        with jobs.db() as conn:
            init(conn)
            result["uncertain"]+=conn.execute("UPDATE incident_outbox SET state='uncertain',updated_at=? WHERE state='sending'",(operations.clock().isoformat(),)).rowcount
        for _ in range(limit):
            with jobs.db() as conn:
                row=conn.execute("""SELECT o.*,i.signal,i.severity FROM incident_outbox o JOIN incidents i ON i.id=o.incident_id
                    WHERE o.state='pending' ORDER BY o.created_slot, CASE o.event WHEN 'opened' THEN 0 ELSE 1 END,o.id LIMIT 1""").fetchone()
                if row is None:
                    break
                route=routes.get(row["route"])
                matches=route is not None and route.scope==row["scope"] and _fingerprint(route)==row["fingerprint"]
                state="sending" if matches else "blocked"
                conn.execute("UPDATE incident_outbox SET state=?,updated_at=? WHERE id=?",(state,operations.clock().isoformat(),row["id"]))
            if state=="blocked":
                result[state]+=1
                continue
            try:
                adapters.send(route,_message(row))
                state="delivered"
            except Exception:
                state="uncertain"
            with jobs.db() as conn:
                conn.execute("UPDATE incident_outbox SET state=?,updated_at=? WHERE id=? AND state='sending'",(state,operations.clock().isoformat(),row["id"]))
            result[state]+=1
    return result


def outbox_status():
    profile()
    with jobs.db() as conn:
        init(conn)
        result=dict.fromkeys(("pending","sending","delivered","uncertain","blocked"),0)
        for row in conn.execute("SELECT state,count(*) FROM incident_outbox GROUP BY state"):
            if row[0] in result:
                result[row[0]]=row[1]
        return result


def quarantine():
    """Required after restoring a backup, before allowing notification delivery."""
    with FileLock(str(jobs.path())+".incident-delivery.lock",timeout=0):
        with jobs.db() as conn:
            init(conn)
            count=conn.execute("UPDATE incident_outbox SET state='uncertain',updated_at=? WHERE state IN ('pending','sending')",(operations.clock().isoformat(),)).rowcount
    return {"quarantined":count}
