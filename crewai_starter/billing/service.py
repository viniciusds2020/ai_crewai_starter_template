"""Durable billing snapshots in the same SQLite transaction as metered work.

Operator opens and closes cycles; client only sees its own read-only statement.
No payment, tax invoice (NFS-e), card, external API or automatic collection.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from ..governance.policy import enabled, saas_enabled, read_policy, assert_action, GovernanceError, ID
from .contracts import Pricing, Tariff, PeriodRef
import re

MAX_PERIODS=4096
MAX_JOB_ENTRIES=200_000
MAX_COUNT=1_000_000_000
UNITS=("agent_jobs","automation_records","process_runs")


def month():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def next_month(value):
    y,m=map(int,value.split("-"))
    return f"{y+1:04}-01" if m==12 else f"{y:04}-{m+1:02}"


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def active():
    mode=os.getenv("STARTER_BILLING","off")
    if mode not in {"on","off"}:
        raise GovernanceError(503,"Invalid billing mode.")
    if mode=="on" and (not enabled() or not saas_enabled()):
        raise GovernanceError(503,"Billing requires enforced SaaS governance.")
    return mode=="on"


def required():
    if not active():
        raise GovernanceError(404,"Billing unavailable.")


def pricing():
    required()
    try:
        p=Path(os.environ["STARTER_BILLING_PRICING"])
        if p.is_symlink() or not p.is_file():
            raise ValueError
        with p.open("rb") as f:
            raw=f.read(64*1024+1)
        if len(raw)>64*1024:
            raise ValueError
        return Pricing.model_validate_json(raw)
    except Exception:
        raise GovernanceError(503,"Billing pricing unavailable or invalid.") from None


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS billing_periods(
        tenant TEXT NOT NULL, period TEXT NOT NULL, tariff TEXT NOT NULL,
        opened_at TEXT NOT NULL, closed_at TEXT,
        agent_jobs INTEGER NOT NULL DEFAULT 0, automation_records INTEGER NOT NULL DEFAULT 0,
        process_runs INTEGER NOT NULL DEFAULT 0, automation_runs INTEGER NOT NULL DEFAULT 0,
        statement TEXT, PRIMARY KEY(tenant,period))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS billing_job_costs(
        job_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, period TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('pending','known','unknown')),
        cost_micro_usd INTEGER, tokens INTEGER)""")
    conn.execute("CREATE INDEX IF NOT EXISTS billing_job_period ON billing_job_costs(tenant,period)")


def _get(conn,tenant,period):
    return conn.execute("SELECT * FROM billing_periods WHERE tenant=? AND period=?",(tenant,period)).fetchone()


def _compatible(row,plan):
    if row is None or row["closed_at"] is not None or plan is None or not plan.active:
        return False
    tariff=Tariff.model_validate_json(row["tariff"])
    return tariff.code==plan.code and (plan.monthly_fee_brl_cents is None or tariff.monthly_fee_brl_cents==plan.monthly_fee_brl_cents)


def metering_enabled(conn,period):
    if active():
        return True
    # A mismatched API/worker flag must not silently bypass an enrolled cycle.
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='billing_periods'").fetchone():
        if conn.execute("SELECT 1 FROM billing_periods WHERE period=? AND closed_at IS NULL LIMIT 1",(period,)).fetchone():
            raise GovernanceError(503,"Open billing cycle requires metering enabled.")
    return False


def eligible(conn,tenant,plan,period):
    if not metering_enabled(conn,period):
        return True
    init(conn)
    return _compatible(_get(conn,tenant,period),plan)


def admission(conn,tenant,plan,period):
    if not eligible(conn,tenant,plan,period):
        raise GovernanceError(409,"Billing period is not open for this plan.")


def reserve(conn,tenant,plan,period,unit,quantity=1,*,automation_run=False):
    if not metering_enabled(conn,period):
        return
    if unit not in UNITS or type(quantity) is not int or not 1<=quantity<=MAX_COUNT:
        raise GovernanceError(503,"Invalid billing meter.")
    admission(conn,tenant,plan,period)
    # Column is selected only from the hard-coded allowlist.
    row=_get(conn,tenant,period)
    if row[unit]>MAX_COUNT-quantity or (automation_run and row["automation_runs"]>=MAX_COUNT):
        raise GovernanceError(503,"Billing meter capacity reached.")
    conn.execute(f"UPDATE billing_periods SET {unit}={unit}+?,automation_runs=automation_runs+? WHERE tenant=? AND period=?",
                 (quantity,int(automation_run),tenant,period))


def start_job(conn,job,plan,period):
    if not metering_enabled(conn,period):
        return
    init(conn)
    if conn.execute("SELECT count(*) FROM billing_job_costs").fetchone()[0]>=MAX_JOB_ENTRIES:
        raise GovernanceError(503,"Billing job ledger capacity reached.")
    reserve(conn,job["tenant"],plan,period,"agent_jobs")
    conn.execute("INSERT INTO billing_job_costs VALUES(?,?,?,'pending',NULL,NULL)",
                 (job["id"],job["tenant"],period))


def complete_job(conn,job_id,usage=None):
    # Complete an already metered attempt even if an operator disabled admission.
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='billing_job_costs'").fetchone():
        return
    row=conn.execute("SELECT * FROM billing_job_costs WHERE job_id=?",(job_id,)).fetchone()
    if row is None:
        return
    if row["state"]!="pending":
        raise GovernanceError(409,"Billing job cost already settled.")
    period=_get(conn,row["tenant"],row["period"])
    if period is None or period["closed_at"] is not None:
        raise GovernanceError(503,"Billing job period unavailable.")
    # Only the integer LLMOps estimate (including proven pre-dispatch 0) is
    # accepted; legacy float estimates cannot establish a complete cost basis.
    cost=usage.llmops_cost_micro_usd if usage is not None else None
    tokens=usage.total_tokens if usage is not None and usage.reports and not usage.incomplete else None
    if type(cost) is not int or not 0<=cost<=10**15:
        cost=None
    if type(tokens) is not int or not 0<=tokens<=MAX_COUNT:
        tokens=None
    conn.execute("UPDATE billing_job_costs SET state=?,cost_micro_usd=?,tokens=? WHERE job_id=?",
                 ("known" if cost is not None else "unknown",cost,tokens,job_id))


def _bound_tenant(tenant):
    if not isinstance(tenant,str) or not re.fullmatch(ID,tenant):
        raise GovernanceError(422,"Invalid tenant.")
    policy,_=read_policy()
    return next((t for t in policy.tenants if t.id==tenant),None)


def open_period(tenant,period):
    """Operator command: enroll current or next UTC month, immutable snapshot."""
    required()
    PeriodRef(period=period)
    now=month()
    if period not in {now,next_month(now)}:
        raise GovernanceError(409,"Only current or next cycle can be opened.")
    company=_bound_tenant(tenant)
    if company is None or company.plan is None or not company.plan.active:
        raise GovernanceError(404,"Active tenant plan not found.")
    from ..platform import store
    with store.db() as conn:
        init(conn)
        old=_get(conn,tenant,period)
        if old:
            if not _compatible(old,company.plan):
                raise GovernanceError(409,"Existing billing snapshot cannot be changed.")
            return {"tenant":tenant,"period":period,"status":"open"}
        tariff=next((p for p in pricing().plans if p.code==company.plan.code),None)
        if tariff is None or (company.plan.monthly_fee_brl_cents is not None and company.plan.monthly_fee_brl_cents!=tariff.monthly_fee_brl_cents):
            raise GovernanceError(409,"Tariff and governed plan disagree.")
        if conn.execute("SELECT count(*) FROM billing_periods").fetchone()[0]>=MAX_PERIODS:
            raise GovernanceError(503,"Billing period capacity reached.")
        conn.execute("INSERT INTO billing_periods(tenant,period,tariff,opened_at) VALUES(?,?,?,?)",
                     (tenant,period,tariff.model_dump_json(),timestamp()))
        return {"tenant":tenant,"period":period,"status":"open"}


def _report(conn,row,*,closing_at=None):
    if row["statement"]:
        return json.loads(row["statement"])
    tariff=Tariff.model_validate_json(row["tariff"])
    lines=[]
    for unit in UNITS:
        q=row[unit]
        rate=getattr(tariff,unit)
        overage=max(0,q-rate.included)
        lines.append({"unit":unit,"used":q,"included":rate.included,"overage":overage,
                      "overage_brl_cents":rate.overage_brl_cents,"amount_brl_cents":overage*rate.overage_brl_cents})
    subtotal=tariff.monthly_fee_brl_cents+sum(x["amount_brl_cents"] for x in lines)
    counts={"known":0,"unknown":0,"pending":0}
    known_micro=observed_tokens=unknown_tokens=0
    # Python integer sums avoid SQLite signed-64-bit aggregate overflow.
    for cost in conn.execute("SELECT state,cost_micro_usd,tokens FROM billing_job_costs WHERE tenant=? AND period=?",(row["tenant"],row["period"])):
        counts[cost["state"]]+=1
        known_micro+=cost["cost_micro_usd"] or 0
        observed_tokens+=cost["tokens"] or 0
        unknown_tokens+=int(cost["tokens"] is None)
    if sum(counts.values())!=row["agent_jobs"]:
        raise GovernanceError(503,"Billing job ledger inconsistent.")
    complete=not counts["unknown"] and not counts["pending"]
    fx=tariff.fx_micro_brl_per_usd
    cost_brl=(known_micro*fx+10**10-1)//10**10 if fx is not None else None
    return {"tenant":row["tenant"],"period":row["period"],"currency":"BRL","plan_code":tariff.code,
            "status":"closed" if closing_at else "open","opened_at":row["opened_at"],"closed_at":closing_at,
            "monthly_fee_brl_cents":tariff.monthly_fee_brl_cents,"lines":lines,"total_brl_cents":subtotal,
            "automation_runs":row["automation_runs"],"model_cost":{"known_micro_usd":known_micro,
                "known_jobs":counts["known"],"unknown_jobs":counts["unknown"],"pending_jobs":counts["pending"],
                "complete":complete,"observed_tokens":observed_tokens,"jobs_without_tokens":unknown_tokens,
                "fx_micro_brl_per_usd":fx,"known_brl_cents":cost_brl,
                "revenue_less_model_cost_brl_cents":subtotal-cost_brl if complete and fx is not None else None},
            "document_type":"commercial_usage_statement","payment_status":"not_processed"}


def close_period(tenant,period):
    """Past cycle only. Refuse unresolved in-flight cost; freeze report exactly once."""
    required()
    PeriodRef(period=period)
    if not isinstance(tenant,str) or not re.fullmatch(ID,tenant):
        raise GovernanceError(422,"Invalid tenant.")
    if period>=month():
        raise GovernanceError(409,"Only a past cycle can be closed.")
    from ..platform import store
    with store.db() as conn:
        init(conn)
        row=_get(conn,tenant,period)
        if row is None:
            raise GovernanceError(404,"Billing period not found.")
        if row["statement"]:
            return json.loads(row["statement"])
        report=_report(conn,row,closing_at=timestamp())
        if report["model_cost"]["pending_jobs"]:
            raise GovernanceError(409,"Billing period has unfinished model attempts.")
        conn.execute("UPDATE billing_periods SET closed_at=?,statement=? WHERE tenant=? AND period=?",
                     (report["closed_at"],json.dumps(report,sort_keys=True,separators=(",",":")),tenant,period))
        return report


def _scope():
    access=assert_action("saas_usage")
    required()
    if access is None:
        raise GovernanceError(403,"Billing access denied.")
    return access.tenant.id


def list_periods():
    tenant=_scope()
    from ..platform import store
    with store.db() as conn:
        init(conn)
        rows=conn.execute("SELECT period,closed_at,opened_at FROM billing_periods WHERE tenant=? ORDER BY period DESC LIMIT 60",(tenant,))
        return {"tenant":tenant,"current_period":month(),"periods":[{"period":r["period"],"status":"closed" if r["closed_at"] else "open","opened_at":r["opened_at"],"closed_at":r["closed_at"]} for r in rows]}


def operator_report(tenant,period):
    required()
    PeriodRef(period=period)
    if not isinstance(tenant,str) or not re.fullmatch(ID,tenant):
        raise GovernanceError(422,"Invalid tenant.")
    from ..platform import store
    with store.db() as conn:
        init(conn)
        row=_get(conn,tenant,period)
        if not row:
            raise GovernanceError(404,"Billing period not found.")
        return _report(conn,row)


def statement(request):
    # Commercial customer statement excludes internal margin/FX/model cost.
    report=operator_report(_scope(),request.period)
    return {k:v for k,v in report.items() if k!="model_cost"}


def preflight():
    required()
    prices=pricing()
    policy,_=read_policy()
    from ..platform import store
    with store.db() as conn:
        init(conn)
        for t in policy.tenants:
            if t.plan and t.plan.active:
                # Active periods, not mutable tariff files, establish commercial terms.
                if not eligible(conn,t.id,t.plan,month()):
                    raise GovernanceError(503,"An active tenant has no open billing period.")
                if not any(p.code==t.plan.code for p in prices.plans):
                    raise GovernanceError(503,"Active plan missing from tariff catalog.")
