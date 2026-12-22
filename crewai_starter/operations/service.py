"""Tenant operational indicators and operator-only local readiness sampling."""
import json
import logging
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from ..governance.policy import GovernanceError, assert_action
from ..platform import store as jobs
from ..saas import limits
from ..triggers import store as triggers

BUCKETS = (50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000, 60000)
RETENTION = 35
CAPACITY = 4096
SLOT_SECONDS = 300
JOB_STATES = ("queued", "running", "review", "approved", "rejected", "cancelled", "failed")
PROCESS_STATES = ("queued", "running", "waiting_approval", "waiting_agent", "completed", "failed", "cancelled", "rejected")
RUN_STATES = ("queued", "running", "completed", "failed")
log = logging.getLogger(__name__)


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    days: Literal[1, 7, 30] = 7


class SLO(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    minimum_samples: int = Field(ge=1, le=10000)
    api_success_bps: int = Field(ge=0, le=10000)
    api_p95_ms: Literal[50,100,250,500,1000,2500,5000,10000,30000,60000]
    job_success_bps: int = Field(ge=0, le=10000)
    job_queue_p95_ms: int = Field(ge=1, le=86400000)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plans: dict[str, SLO] = Field(min_length=1, max_length=32)
    readiness_success_bps: int = Field(ge=0, le=10000)
    readiness_coverage_bps: int = Field(ge=1, le=10000)


def active():
    flag = os.getenv("STARTER_OPERATIONAL_OBSERVABILITY", "off")
    if flag not in ("off", "on") or (flag == "on" and not limits.on()):
        raise GovernanceError(503, "Invalid operational observability configuration.")
    return flag == "on"


def profile():
    if not active():
        raise GovernanceError(404, "Operational observability is disabled.")
    try:
        path = Path(os.environ["STARTER_OPERATIONAL_PROFILE"])
        if path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as file:
            data = file.read(65537)
        if len(data) > 65536:
            raise ValueError
        result = Profile.model_validate_json(data)
        plans, _ = limits.plans()
        if any(p.active and p.code not in result.plans for p in plans.values()):
            raise ValueError
        return result, plans
    except Exception:
        raise GovernanceError(503, "Operational SLO profile unavailable or invalid.") from None


def preflight():
    profile()


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS operational_api_daily (
        tenant TEXT NOT NULL, day TEXT NOT NULL, ok INTEGER NOT NULL,
        client_error INTEGER NOT NULL, server_error INTEGER NOT NULL, hist TEXT NOT NULL,
        PRIMARY KEY(tenant, day))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS operational_readiness (
        slot INTEGER PRIMARY KEY, ready INTEGER NOT NULL CHECK(ready IN (0,1)))""")


def clock():
    return datetime.now(timezone.utc)


def window(days):
    ReportRequest(days=days)
    end = clock()
    start = (end - timedelta(days=days-1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, end


def observe(tenant, status, elapsed_ms):
    """Fixed-size daily aggregates; never store URLs, identities, bodies or errors."""
    if not active() or not 200 <= status < 600:
        return
    day = clock().date()
    with jobs.db() as conn:
        init(conn)
        conn.execute("DELETE FROM operational_api_daily WHERE day<?", ((day-timedelta(days=RETENTION-1)).isoformat(),))
        row = conn.execute("SELECT ok,client_error,server_error,hist FROM operational_api_daily WHERE tenant=? AND day=?", (tenant,day.isoformat())).fetchone()
        ok, client, server, hist = (row[0],row[1],row[2],json.loads(row[3])) if row else (0,0,0,[0]*(len(BUCKETS)+1))
        if row is None and conn.execute("SELECT count(*) FROM operational_api_daily").fetchone()[0] >= CAPACITY:
            raise RuntimeError("Operational metric capacity reached.")
        if status < 400:
            ok += 1
            hist[next((i for i,b in enumerate(BUCKETS) if elapsed_ms <= b), len(BUCKETS))] += 1
        elif status < 500:
            client += 1
        else:
            server += 1
        conn.execute("INSERT OR REPLACE INTO operational_api_daily VALUES(?,?,?,?,?,?)",
                     (tenant,day.isoformat(),ok,client,server,json.dumps(hist)))


def observe_safely(tenant, status, elapsed_ms):
    try:
        observe(tenant,status,elapsed_ms)
    except Exception:
        # Never change a business response due to instrumentation failure.
        log.warning("operational_api_sample_dropped")


def ratio(n,d):
    return n*10000//d if d else None


def percentile(values):
    return sorted(values)[math.ceil(len(values)*.95)-1] if values else None


def histogram_percentile(hist):
    n = sum(hist)
    if not n:
        return None, False
    rank = math.ceil(n*.95)
    for i,count in enumerate(hist):
        rank -= count
        if rank <= 0:
            return (BUCKETS[i],False) if i<len(BUCKETS) else (None,True)
    raise ValueError("Invalid histogram")


def duration(begin,end):
    if not begin or not end:
        return None
    try:
        seconds = (datetime.fromisoformat(end)-datetime.fromisoformat(begin)).total_seconds()
        return math.ceil(seconds*1000) if seconds >= 0 else None
    except (ValueError,TypeError,OverflowError):
        return None


def states(rows, allowed):
    result = dict.fromkeys(allowed,0)
    result["unknown"] = 0
    for row in rows:
        key = row["status"] if row["status"] in allowed else "unknown"
        result[key] += 1
    return result


def objective(value, target, samples, minimum, *, upper=False, overflow=False):
    status = "no_data" if samples < minimum or (value is None and not overflow) else (
        "fail" if overflow or (value>target if upper else value<target) else "pass")
    return {"value":value,"target":target,"samples":samples,"minimum_samples":minimum,"status":status}


def _exists(conn, table):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _report(tenant, plan, slo, days):
    start,end = window(days)
    scope = (tenant,start.isoformat(),end.isoformat())
    with jobs.db() as conn:
        init(conn)
        ok=client=server=0
        hist=[0]*(len(BUCKETS)+1)
        for row in conn.execute("SELECT ok,client_error,server_error,hist FROM operational_api_daily WHERE tenant=? AND day BETWEEN ? AND ?", (tenant,start.date().isoformat(),end.date().isoformat())):
            ok+=row[0];client+=row[1];server+=row[2]
            hist=[a+b for a,b in zip(hist,json.loads(row[3]), strict=True)]
        rows=conn.execute("""SELECT j.status,j.created,j.started,
              (SELECT min(e.at) FROM events e WHERE e.job_id=j.id AND e.status IN ('review','failed') AND e.at>=j.started AND e.at<=?) AS finished
              FROM jobs j WHERE j.tenant=? AND j.created BETWEEN ? AND ?""", (end.isoformat(),*scope)).fetchall()
        js=states(rows,JOB_STATES)
        queue=[v for r in rows if (v:=duration(r["created"],r["started"])) is not None]
        execution=[v for r in rows if (v:=duration(r["started"],r["finished"])) is not None]
        proc=conn.execute("SELECT status,created,updated FROM processes WHERE tenant=? AND created BETWEEN ? AND ?",scope).fetchall() if _exists(conn,"processes") else []
        ps=states(proc,PROCESS_STATES)
        process_times=[v for r in proc if r["status"] in ("completed","failed","cancelled","rejected") and (v:=duration(r["created"],r["updated"])) is not None]
        limits.init_meter(conn)
        automation=conn.execute("SELECT coalesce(sum(runs),0),coalesce(sum(records),0) FROM saas_automation_daily WHERE tenant=? AND day BETWEEN ? AND ?",(tenant,start.date().isoformat(),end.date().isoformat())).fetchone()
    with triggers.db() as conn:
        ts=states(conn.execute("SELECT status FROM runs WHERE tenant=? AND created BETWEEN ? AND ?",scope), RUN_STATES)
    p95,overflow=histogram_percentile(hist)
    success=js["review"]+js["approved"]+js["rejected"]
    outcomes=success+js["failed"]
    q95=percentile(queue)
    minimum=slo.minimum_samples
    return {"tenant":tenant,"plan":plan,"days":days,"start_utc":start.isoformat(),"as_of_utc":end.isoformat(),
        "api":{"successful":ok,"client_errors":client,"server_errors":server,"success_bps":ratio(ok,ok+server),
               "p95_upper_ms":p95,"p95_overflow":overflow,"latency_samples":sum(hist)},
        "jobs":{"states":js,"execution_success_bps":ratio(success,outcomes),"queue_p95_ms":q95,"queue_samples":len(queue),
                "execution_p95_ms":percentile(execution),"execution_samples":len(execution)},
        "processes":{"states":ps,"end_to_end_p95_ms":percentile(process_times),"duration_samples":len(process_times)},
        "triggers":{"states":ts},"automation":{"attempts":automation[0],"records":automation[1]},
        "objectives":{"api_success_bps":objective(ratio(ok,ok+server),slo.api_success_bps,ok+server,minimum),
                      "api_p95_ms":objective(p95,slo.api_p95_ms,sum(hist),minimum,upper=True,overflow=overflow),
                      "job_success_bps":objective(ratio(success,outcomes),slo.job_success_bps,outcomes,minimum),
                      "job_queue_p95_ms":objective(q95,slo.job_queue_p95_ms,len(queue),minimum,upper=True)}}


def report(days):
    access=assert_action("saas_usage")
    config,_=profile()
    plan=limits.plan_for_current()
    return _report(access.tenant.id,plan.code,config.plans[plan.code],days)


def operator_report(tenant,days):
    config,plans=profile()
    plan=plans.get(tenant)
    if not plan or plan.code not in config.plans:
        raise GovernanceError(404,"Tenant operational profile unavailable.")
    return _report(tenant,plan.code,config.plans[plan.code],days)


def sample():
    """One local readiness observation per five-minute UTC slot; first wins."""
    from ..ops import preflight as readiness
    profile()
    slot=int(clock().timestamp())//SLOT_SECONDS
    ready=readiness()["ready"]
    with jobs.db() as conn:
        init(conn)
        conn.execute("DELETE FROM operational_readiness WHERE slot<?",(slot-RETENTION*86400//SLOT_SECONDS+1,))
        conn.execute("INSERT OR IGNORE INTO operational_readiness VALUES(?,?)",(slot,int(ready)))
        stored=bool(conn.execute("SELECT ready FROM operational_readiness WHERE slot=?",(slot,)).fetchone()[0])
    return {"slot":slot,"ready":stored,"current_ready":ready}


def operator_status(days):
    config,_=profile()
    start,end=window(days)
    low=int(start.timestamp())//SLOT_SECONDS
    high=int(end.timestamp())//SLOT_SECONDS
    expected=high-low+1
    with jobs.db() as conn:
        init(conn)
        n,up=conn.execute("SELECT count(*),coalesce(sum(ready),0) FROM operational_readiness WHERE slot BETWEEN ? AND ?",(low,high)).fetchone()
    coverage=ratio(n,expected)
    availability=ratio(up,n)
    slo=objective(availability,config.readiness_success_bps,n,1)
    if coverage<config.readiness_coverage_bps:
        slo["status"]="no_data"
    return {"days":days,"start_utc":start.isoformat(),"as_of_utc":end.isoformat(),
            "expected_slots":expected,"observed_slots":n,"ready_slots":up,"not_ready_slots":n-up,
            "missing_slots":expected-n,"coverage_bps":coverage,"coverage_target_bps":config.readiness_coverage_bps,
            "observed_readiness_bps":availability,"objective":slo}
