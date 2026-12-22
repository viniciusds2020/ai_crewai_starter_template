"""Read-oriented executive reporting and deterministic Jarvis recommendations.

No agent, workflow, billing or infrastructure action is launched by this module.
"""
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from ..governance.policy import GovernanceError, assert_action, read_policy
from ..saas import limits
from ..platform import store as jobs
from ..triggers import store as triggers
from ..operations import service as operations
from ..billing import service as billing
from ..workforce.catalog import SPECIALISTS, ADVISORY, AUTOMATIONS
from .. import ops
from .contracts import Profile, Period

FLAGS={
    "portal":"STARTER_PORTAL","identity":"STARTER_IDENTITY","billing":"STARTER_BILLING",
    "workflows":"STARTER_WORKFLOW_BUILDER","marketplace":"STARTER_MARKETPLACE",
    "operations":"STARTER_OPERATIONAL_OBSERVABILITY","incidents":"STARTER_INCIDENTS",
    "integrations":"STARTER_INTEGRATIONS",
}

# Fixed catalogue, no tenant documents, workflow payloads or custom tool names.
# Capabilities are evaluated by the existing governed identity and do not confer access.
CATALOG=(
    ("knowledge","knowledge",None,None),
    ("graph","graph",None,None),
    ("structured_data","data_query",None,None),
    ("agents","generate",None,"jobs"),
    ("missions","automation",None,"missions"),
    ("automation","automation",None,"automations"),
    ("processes","automation",None,"processes"),
    ("workflows","automation","workflows","builder"),
    ("marketplace","automation","marketplace","marketplace"),
    ("integration_requests","integration_request","integrations","integrations"),
    ("integration_review","integration_review","integrations","integrations"),
    ("usage","saas_usage",None,"usage"),
    ("billing","saas_usage","billing","billing"),
    ("operations","saas_usage","operations","operations"),
    ("incidents","saas_usage","incidents","incidents"),
    ("audit","audit",None,"audit"),
    ("identity","identity_admin","identity","members"),
)


def active():
    flag=os.getenv("STARTER_COMMAND_CENTER","off")
    if flag not in ("off","on") or (flag=="on" and not limits.on()):
        raise GovernanceError(503,"Invalid command center configuration.")
    return flag=="on"


def profile():
    if not active():
        raise GovernanceError(404,"Command center is disabled.")
    try:
        path=Path(os.environ["STARTER_COMMAND_PROFILE"])
        if path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as f:
            raw=f.read(65537)
        if len(raw)>65536:
            raise ValueError
        config=Profile.model_validate_json(raw)
        policy,_=read_policy()
        tenants={t.id:t for t in policy.tenants}
        accounts={a.tenant:a for a in config.accounts}
        if not set(accounts)<=set(tenants) or any(t.plan.active and t.id not in accounts for t in tenants.values()):
            raise ValueError
        return accounts,tenants
    except Exception:
        raise GovernanceError(503,"Command center profile unavailable or invalid.") from None


def preflight():
    profile()


def features():
    return {key:("configured" if os.getenv(flag,"off")=="on" else
                 "disabled" if os.getenv(flag,"off")=="off" else "invalid") for key,flag in FLAGS.items()}


def catalogue():
    access=assert_action("identity")
    profile()
    configured=features()
    plan=access.tenant.plan
    items=[]
    for code,cap,flag,page in CATALOG:
        if cap not in access.capabilities:
            continue
        enabled=flag is None or configured[flag]=="configured"
        if cap=="generate":
            enabled=enabled and access.tenant.allow_model_processing and plan.jobs_per_day>0 and plan.max_active_jobs>0
        if code in ("processes","workflows","marketplace"):
            enabled=enabled and plan.max_active_processes>0
        if code=="missions":
            enabled=enabled and plan.max_pending_missions>0 and plan.max_retained_missions>0
        if code=="automation":
            enabled=plan.automation_records_per_day>0
        items.append({"code":code,"configured":enabled,"portal_page":page})
    specialists=[]
    if "automation" in access.capabilities:
        for role,(name,objective) in SPECIALISTS.items():
            advisory=tuple(k for k,v in ADVISORY.items() if v==role) if ("generate" in access.capabilities and access.tenant.allow_model_processing and plan.jobs_per_day>0 and plan.max_active_jobs>0) else ()
            deterministic=tuple(k for k,v in AUTOMATIONS.items() if v==role) if plan.automation_records_per_day>0 else ()
            if advisory or deterministic:
                specialists.append({"role":role,"name":name,"objective":objective,"advisory_types":advisory,"automation_types":deterministic})
    return {"coordinator":"Jarvis","capabilities":items,"specialists":specialists,
            "admission_note":"Capabilities are indicative, not live readiness or authorization to execute. Native quotas, approvals and policy still apply."}


@contextmanager
def _read(path_fn,meta):
    path=path_fn()
    ops.private(path.parent,directory=True)
    ops.private(path)
    with closing(ops.connect_ro(path)) as conn:
        conn.row_factory=sqlite3.Row
        conn.execute("BEGIN")
        if conn.execute(f"SELECT mode FROM {meta} WHERE id=1").fetchone()[0]!="saas":
            raise ValueError("Unexpected state trust mode.")
        yield conn


def _exists(conn,name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone() is not None


# Only internal constant table and column identifiers reach the queries.
def _counts(conn,table,scope,allowed,column="status"):
    if not _exists(conn,table):
        return None
    out=dict.fromkeys(allowed,0);out["unknown"]=0
    tenant_column="scope" if table=="incidents" else "tenant"
    for row in conn.execute(f"SELECT {column},count(*) FROM {table} WHERE {tenant_column}=? GROUP BY {column}",(scope,)):
        key=row[0] if row[0] in allowed else "unknown"
        out[key]+=row[1]
    return out


def _job_data(tenant,day,month,configured):
    with _read(jobs.path,"platform_meta") as conn:
        j=_counts(conn,"jobs",tenant,operations.JOB_STATES)
        p=_counts(conn,"processes",tenant,operations.PROCESS_STATES)
        m=_counts(conn,"workforce_missions",tenant,("pending_approval","dispatched","rejected"))
        w=None
        if configured["workflows"]=="configured":
            # Workflow runs are admission mappings, not execution states. Expose
            # only the number of accepted runs; process states are separate.
            w=conn.execute("SELECT count(*) FROM workflow_runs r JOIN workflow_designs d ON d.id=r.workflow_id WHERE d.tenant=?",(tenant,)).fetchone()[0] if _exists(conn,"workflow_runs") and _exists(conn,"workflow_designs") else None
        a=None
        if _exists(conn,"saas_automation_daily"):
            row=conn.execute("""SELECT coalesce(sum(runs),0),coalesce(sum(records),0)
                FROM saas_automation_daily WHERE tenant=? AND day BETWEEN ? AND ?""",(tenant,month+"-01",day)).fetchone()
            a={"reserved_attempts_month":row[0],"reserved_records_month":row[1]}
        elif j is not None and p is not None:
            # Meter table is lazily created at first reservation; no table means
            # no reservation in this initialized store.
            a={"reserved_attempts_month":0,"reserved_records_month":0}
        i=_counts(conn,"incidents",tenant,("open","acknowledged","resolved"),"state") if configured["incidents"]=="configured" else None
        complete=all(v is not None for v in (j,p,m,a)) and (configured["workflows"]!="configured" or w is not None) and (configured["incidents"]!="configured" or i is not None)
        return {"status":"available" if complete else "partial","jobs":j,"processes":p,"missions":m,"workflow_runs_retained":w,
                "automation":a,"incidents":i}


def _trigger_data(tenant):
    with _read(triggers.path,"trigger_meta") as conn:
        runs=_counts(conn,"runs",tenant,operations.RUN_STATES)
        schedules=_counts(conn,"schedules",tenant,("active","completed","cancelled"))
        return {"status":"available" if runs is not None and schedules is not None else "partial","runs":runs,"schedules":schedules}


def _commercial(tenant,month,configured,internal):
    if configured["billing"]!="configured":
        return {"status":configured["billing"],"period":month}
    with _read(jobs.path,"platform_meta") as conn:
        if not _exists(conn,"billing_periods"):
            return {"status":"unavailable","period":month}
        row=billing._get(conn,tenant,month)
        if row is None:
            return {"status":"no_cycle","period":month}
        report=billing._report(conn,row)
        data={"status":report["status"],"period":month,"statement_total_brl_cents":report["total_brl_cents"],
              "payment_status":"not_processed"}
        if internal:
            model=report["model_cost"]
            data.update({"known_model_cost_brl_cents":model["known_brl_cents"],
                         "model_cost_complete":model["complete"] and model["known_brl_cents"] is not None,
                         "unknown_model_jobs":model["unknown_jobs"],"pending_model_jobs":model["pending_jobs"]})
        return data


def _safe(func,default):
    try:
        return func()
    except Exception:
        # Fixed source status only. Never include database errors or secrets.
        return default


def _slo(tenant,days,configured,date):
    if configured["operations"]!="configured":
        return {"status":configured["operations"],"days":days}
    report=operations.operator_report(tenant,days)
    if report["as_of_utc"][:10]!=date:
        return {"status":"unavailable","days":days}
    return {"status":"available","days":days,"objectives":report["objectives"],
            "api_success_bps":report["api"]["success_bps"],"job_execution_success_bps":report["jobs"]["execution_success_bps"]}


def _checklist(account,tenant,configured,commercial):
    attested=account.checklist.model_dump()
    required={f:configured[f] for f in account.required_features}
    missing=[f for f,v in required.items() if v!="configured"]
    billing_expected="billing" in required
    billing_ready=not billing_expected or commercial["status"]=="open"
    complete=tenant.plan.active and account.stage in ("pilot","service") and all(attested.values()) and not missing and billing_ready
    return {"attestations":attested,"required_features":required,"missing_features":missing,
            "billing_cycle_open_if_required":billing_ready,"checklist_complete":complete}


def _recommend(work,trigger,slo,commercial,checklist,configured):
    result=[]
    def add(code,priority,count=None):
        result.append({"code":code,"priority":priority,"count":count})
    if work["status"]!="available" or trigger["status"]!="available":
        add("verify_state", "high")
    incidents=work.get("incidents")
    if incidents:
        pending=incidents["open"]+incidents["acknowledged"]
        if pending:
            add("inspect_incidents","high",pending)
    if configured["incidents"]=="configured" and incidents is None:
        add("verify_incident_source","high")
    if slo["status"]=="available":
        fails=sum(x["status"]=="fail" for x in slo["objectives"].values())
        if fails:
            add("inspect_slo","high",fails)
        if any(x["status"]=="no_data" for x in slo["objectives"].values()):
            add("collect_slo_evidence","medium")
    elif configured["operations"]=="configured":
        add("verify_slo_source","high")
    for key,state,code in (("jobs","review","review_agent_outputs"),("processes","waiting_approval","review_process_approvals"),
                           ("missions","pending_approval","review_missions")):
        counts=work.get(key)
        if counts and counts[state]:
            add(code,"medium",counts[state])
    if configured["billing"]=="configured" and commercial["status"]!="open":
        add("verify_billing_cycle","high")
    if not checklist["checklist_complete"]:
        add("review_pilot_checklist","medium")
    return result


def _snapshot(account,tenant,days,*,internal,now):
    configured=features();day=now.date().isoformat();month=day[:7]
    work=_safe(lambda:_job_data(tenant.id,day,month,configured),{"status":"unavailable"})
    trigger=_safe(lambda:_trigger_data(tenant.id),{"status":"unavailable"})
    commercial=_safe(lambda:_commercial(tenant.id,month,configured,internal),{"status":"unavailable","period":month})
    slo=_safe(lambda:_slo(tenant.id,days,configured,day),{"status":"unavailable","days":days}) if tenant.plan.active else {"status":"inactive","days":days}
    checklist=_checklist(account,tenant,configured,commercial)
    result={"tenant":tenant.id,"plan_code":tenant.plan.code,"policy_active":tenant.plan.active,"stage":account.stage,
            "as_of_utc":now.isoformat(),"work":work,"triggers":trigger,"commercial":commercial,"slo":slo,
            "pilot":checklist,"recommendations":_recommend(work,trigger,slo,commercial,checklist,configured)}
    if internal:
        result["contract_ref"]=account.contract_ref
    return result


def dashboard(days):
    request=Period(days=days)
    access=assert_action("saas_usage")
    accounts,_=profile()
    account=accounts.get(access.tenant.id)
    if account is None:
        raise GovernanceError(404,"Command center account unavailable.")
    return _snapshot(account,access.tenant,request.days,internal=False,now=operations.clock())


def portfolio(days=7):
    request=Period(days=days)
    accounts,tenants=profile()
    now=operations.clock()
    items=[_snapshot(account,tenants[id_],request.days,internal=True,now=now) for id_,account in sorted(accounts.items())]
    statements=[i["commercial"] for i in items if i["commercial"]["status"] in ("open","closed")]
    costs=[r["known_model_cost_brl_cents"] for r in statements if r["known_model_cost_brl_cents"] is not None]
    return {"as_of_utc":now.isoformat(),"period":now.strftime("%Y-%m"),"deployment":ops.preflight(),
            "accounts":items,"summary":{"registered_accounts":len(items),"active_policy_accounts":sum(i["policy_active"] for i in items),
            "checklist_complete_accounts":sum(i["pilot"]["checklist_complete"] for i in items),
            "statement_accounts":len(statements),"open_statement_accounts":sum(r["status"]=="open" for r in statements),
            "statement_total_brl_cents":sum(r["statement_total_brl_cents"] for r in statements) if statements else None,
            "model_cost_brl_accounts":len(costs),"known_model_cost_brl_cents":sum(costs) if costs else None,
            "model_cost_complete_accounts":sum(r["model_cost_complete"] for r in statements)}}
